-- ===================================================================
--   STREFA 1: CACHE LIVE (stan bieżący) -> Wiersze opisują aktualny stan gracza. Każde pobranie z API nadpisuje poprzednie wartości (np. ELO po ostatnim meczu).
--   STREFA 2: POINT-IN-TIME STORE (historia i migawki) -> Wiersze opisują konkretny mecz lub migawkę z określonego momentu w czasie. Dane domenowe raz zapisane nie ulegają zmianie (zmieniają się wyłącznie techniczne statusy kolejek: history_status, tracker_queue).
--
--   Czy dane domenowe wiersza zmienią się po ponownym pobraniu z API?
--     |tak -> STREFA 1 (CACHE LIVE)|           |nie -> STREFA 2 (POINT-IN-TIME STORE)|
-- ----------------------------------------------------------------------
--   ZASADA ANTY-LEAKAGE: Do predykcji meczu docelowego wolno użyć wyłącznie informacji znanych PRZED jego rozpoczęciem (started_at).
--   - Granica dla meczu docelowego: started_at (moment startu meczu).
--   - Warunek dla meczów z historii gracza: history.finished_at < target.started_at (mecz historyczny musiał zakończyć się przed startem meczu przewidzianego).
--   Przykład: Gracz miał przed meczem 1221 ELO, wygrał (+25), więc w profilu pobranym po meczu ma 1246 (players_cache.elo, Strefa 1). Użycie wartości 1246 w treningu spowodowałoby wyciek informacji z przyszłości. Dlatego model korzysta z ELO sprzed meczu zapisanego w match_rosters.elo_before (Strefa 2).
-- ----------------------------------------------------------------------
--   ZASTOSOWANIE STREF W SYSTEMIE
--
--   1. Zbieranie danych (track.py działa w pętli ciągłej, enrich_history.py dociąga historię graczy):
--        Strefa 1: utrzymuje pulę śledzonych graczy (tracked_players) i ich aktualne profile (players_cache).
--        Strefa 2: gromadzi zebrane mecze, migawki pomeczowe oraz historię sprzed meczu.
--
--   2. Trening modelu: WYŁĄCZNIE Strefa 2.
--   3. Predykcja meczu na żywo w aplikacji: Strefa 1 (aktualne profile graczy w lobby) oraz Strefa 2 (ich dotychczasowa historia).
-- ======================================================================
-- WAŻNE: SQLite wymaga włączenia kluczy obcych (PRAGMA foreign_keys = ON) przy każdym nowym połączeniu z bazą.
-- W klasie DBManager (db_manager.py) instrukcja ta jest wykonywana automatycznie przy otwieraniu połączenia w metodzie transaction().

-- ═══════════════════════════════════════════════════════════════════════
-- ════════ STREFA 1: CACHE LIVE ════════
-- ═══════════════════════════════════════════════════════════════════════

-- Obecny profil gracza służy jako cel kluczy obcych (FK) 
-- oraz do predykcji live w GUI tuż przed meczem
CREATE TABLE  IF NOT EXISTS players_cache (
    player_id         TEXT PRIMARY KEY NOT NULL,
    nickname          TEXT NOT NULL,
    country           TEXT,
    activated_at      INTEGER,
    skill_level       INTEGER,
    elo               INTEGER,
    stats_json        TEXT CHECK(stats_json IS NULL OR json_valid(stats_json)), -- statystyki lifetime w formacie JSON
    cs2_matches_count INTEGER DEFAULT 0 NOT NULL,                               -- liczba rozegranych meczów CS2 
    all_matches_count INTEGER DEFAULT 0 NOT NULL,                               -- liczba rozegranych meczów wszystkich gier (CS2 + cs_go). Obecnie tą liczbę zwieksza tylko CS2
    first_seen        INTEGER DEFAULT (CAST(strftime('%s', 'now') AS INTEGER)), -- kiedy pierwszy raz wykryto gracza w systemie
    cached_at         INTEGER DEFAULT (CAST(strftime('%s', 'now') AS INTEGER)), -- kiedy ostatnio zaktualizowano dane gracza w cache
    raw_json          TEXT CHECK(raw_json IS NULL OR json_valid(raw_json))
);

-- Pula graczy monitorowanych przez track.py.
-- regularnie sprawdza historię gracza w celu wykrycia nowo rozegranych meczów.
CREATE TABLE IF NOT EXISTS tracked_players (
    player_id              TEXT PRIMARY KEY NOT NULL,
    nickname               TEXT NOT NULL,
    last_seen_match        TEXT,         -- ostatni znany match_id (wykrycie nowego)
    added_at               INTEGER DEFAULT (CAST(strftime('%s', 'now') AS INTEGER)),
    level_band             INTEGER,      -- poziom 1-10
    last_elo               INTEGER,      -- ELO z ostatniej migawki
    last_elo_at            INTEGER,      -- kiedy zrobiono tę migawkę
    last_matches           INTEGER,      -- lifetime "Matches" z tej migawki
    last_seen_finished_at  INTEGER,      -- koniec ostatniego znanego meczu
    last_polled_at         INTEGER,      -- ostatnie sprawdzenie historii
    active                 INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
    deactivated_at         INTEGER,      -- kiedy wypadł z puli (brak gier)
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE -- blokuje dodanie do tracked_players gracza, którego nie ma w players_cache
);
-- szybkie pobieranie aktywnych graczy oczekujących na sprawdzenie (active = 1 AND last_polled_at <= ?).
CREATE INDEX IF NOT EXISTS idx_tracked_poll ON tracked_players(active, last_polled_at);


-- Powiązania między graczami. Lista znajomych to stan z chwili pobrania profilu.
CREATE TABLE IF NOT EXISTS player_friends (
    player_id  TEXT NOT NULL,
    friend_id  TEXT NOT NULL,
    fetched_at INTEGER,          -- kiedy pobrano profil z tą znajomością
    PRIMARY KEY (player_id, friend_id),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);
-- Indeks przyspieszający wyszukiwanie w drugą stronę
CREATE INDEX IF NOT EXISTS idx_friend ON player_friends(friend_id);


-- ═══════════════════════════════════════════════════════════════════════
-- ════════ STREFA 2: POINT-IN-TIME STORE (trening, anty-leakage) ════════
-- ═══════════════════════════════════════════════════════════════════════

-- lista zebranych, zakończonych meczów ogólne statystyki drużyn bez podziałów na konkretnych graczy tylko na drużyny.
CREATE TABLE IF NOT EXISTS collected_matches (
    match_id              TEXT PRIMARY KEY NOT NULL,
    game_mode             TEXT NOT NULL,       -- np. "5v5", "1v1", "2v2"
    competition_type      TEXT,               -- np. "matchmaking", "hub", "championship"
    region                TEXT,               -- np. "EU", "NA"
    map                   TEXT NOT NULL,
    started_at            INTEGER NOT NULL,   -- Czas rozpoczęcia (granica anty-leakage i time-split: bierane pod uwage tylko dane sprzed tej chwili)
    finished_at           INTEGER NOT NULL,   -- Czas zakończenia (track.py potrzebuje do odczekania kilku minut przed pobraniem statystyk)
    winner_team           TEXT NOT NULL CHECK(winner_team IN ('faction1', 'faction2')),      -- 'faction1' lub 'faction2'
    calculate_elo         INTEGER CHECK(calculate_elo IN (0, 1)),   -- czy mecz liczy się do ELO

    -- Wyniki końcowe
    f1_score              INTEGER NOT NULL,            -- Ilość wygranych rund Frakcji 1 (np. 13)
    f2_score              INTEGER NOT NULL,            -- Ilość wygranych rund Frakcji 2 (np. 10)

    -- Statystyki przedmeczowe (Frakcja 1)
    f1_win_probability    REAL,               -- np. 0.52
    f1_rating             INTEGER,            -- Średnie ELO drużyny (np. 1799)
    f1_avg_skill_level    REAL,               -- Średni poziom drużyny (REAL dla precyzyjnej średniej, np. 8.4)
    f1_min_skill_level    INTEGER,            -- Minimalny poziom w drużynie (np. 5)
    f1_max_skill_level    INTEGER,            -- Maksymalny poziom w drużynie (np. 10)

    -- Statystyki przedmeczowe (Frakcja 2)
    f2_win_probability    REAL,               -- np. 0.48
    f2_rating             INTEGER,            -- Średnie ELO drużyny (np. 1768)
    f2_avg_skill_level    REAL,
    f2_min_skill_level    INTEGER,
    f2_max_skill_level    INTEGER,

    -- Polisa ubezpieczeniowa
    raw_json              TEXT CHECK(raw_json IS NULL OR json_valid(raw_json)),
    raw_stats_json        TEXT CHECK(raw_stats_json IS NULL OR json_valid(raw_stats_json)),

    -- Status wzbogacania historii meczu przez enrich_history.py, czy do meczu pobrano już hisorię "x" meczy dla każdego gracza.
    history_status        TEXT NOT NULL DEFAULT 'PENDING' CHECK (history_status IN ('PENDING', 'DONE', 'FAILED')) 

);

-- Optymalizacja podziału zbioru danych (Time-Series Split w uczeniu maszynowym wg momentu rozpoczęcia)
CREATE INDEX IF NOT EXISTS idx_cm_started_at ON collected_matches(started_at);

-- szybkie pobieranie najnowszych meczów dla puli kandydatów 
CREATE INDEX IF NOT EXISTS idx_matches_time ON collected_matches(finished_at);

-- szybkie wybieranie meczów oczekujących na pobranie historii (WHERE history_status = 'PENDING')
CREATE INDEX IF NOT EXISTS idx_cm_history_status ON collected_matches(history_status);


-- Tabela łącznikowa (10 graczy na mecz) z rekonstrukcją stanu przedmeczowego graczy.
-- Przechowuje skład, wyliczone ELO sprzed meczu oraz weryfikację spójności migawek.
CREATE TABLE IF NOT EXISTS match_rosters (
    match_id          TEXT NOT NULL,
    player_id         TEXT NOT NULL,
    team              TEXT NOT NULL CHECK(team IN ('faction1', 'faction2')),
    membership        TEXT,      -- Typ konta FACEIT (np. "premium")
    skill_level       INTEGER,   -- Poziom FACEIT w chwili meczu (0 lvl to NULL)
    is_leader         INTEGER CHECK(is_leader IN (0, 1)),   --  1 to kapitan drużyny

    -- Rekonstrukcja stanu ELO sprzed meczu
    elo_after         INTEGER,   -- ELO z profilu po meczu (!!! zawiera wynik meczu, NIE UŻYWAĆ w cechach ML !!!)
    elo_before        INTEGER,   -- ELO sprzed meczu (estymowane/szacowane z delty drużyny, dostępne dla wszystkich 10 graczy)
    elo_before_exact  INTEGER,   -- Prawdziwe ELO z poprzedniej migawki (tylko śledzeni gracze, dzieki temu mogę zweryfikować błąd estymacji)

    -- Integralność migawek
    snapshot_at       INTEGER,   -- Znacznik czasu pobrania profilu po meczu
    snapshot_ok       INTEGER CHECK(snapshot_ok IN (0, 1)),  -- 1 = gracz nie grał nic po tym meczu (migawka spójna)
                                                             -- 0 = gracz rozegrał kolejny mecz (!!! odrzuć cechy lifetime w ML !!!)

    PRIMARY KEY (match_id, player_id),
    FOREIGN KEY (match_id) REFERENCES collected_matches(match_id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

-- Indeks do wyszukiwania historii i meczów danego gracza.
CREATE INDEX IF NOT EXISTS idx_roster_player ON match_rosters(player_id);
CREATE INDEX IF NOT EXISTS idx_roster_match ON match_rosters(match_id);


-- Szczegółowe statystyki gracza w obrębie danego meczu.
CREATE TABLE IF NOT EXISTS player_match_stats (
    -- klucze i metadane
    player_id                    TEXT NOT NULL,
    match_id                     TEXT NOT NULL,
    skill_level                  INTEGER,   -- Poziom FACEIT w momencie meczu (INTEGER, bo pojedyncza wartość)
    
    -- informacje o wyniku
    team                         TEXT NOT NULL CHECK(team IN ('faction1', 'faction2')),  -- Frakcja, w której grał gracz
    rounds                       INTEGER,   -- Liczba rozegranych rund
    result                       INTEGER NOT NULL CHECK(result IN (0, 1)),   -- 1 wygrana / 0 przegrana
    final_score                  INTEGER,   -- Wynik końcowy drużyny gracza (np. 13)
    first_half_score             INTEGER,   
    second_half_score            INTEGER,   
    overtime_score               INTEGER,   
    score_diff                   INTEGER,   -- Różnica rund (np. 13-10 = 3)
    
    -- podstawowe
    kills                        INTEGER,
    deaths                       INTEGER,
    assists                      INTEGER,
    mvps                         INTEGER,
    headshots                    INTEGER,
    headshots_pct                REAL,      -- "Headshots %"
    kd_ratio                     REAL,      -- "K/D Ratio"
    kr_ratio                     REAL,      -- "K/R Ratio"
    adr                          REAL,
    damage                       REAL,
    
    -- multikille
    double_kills                 INTEGER,
    triple_kills                 INTEGER,
    quadro_kills                 INTEGER,
    penta_kills                  INTEGER,
    
    -- otwarcia / entry
    entry_count                  INTEGER,
    entry_wins                   INTEGER,
    first_kills                  INTEGER,
    match_entry_rate             REAL,
    match_entry_success_rate     REAL,
    
    -- clutche
    clutch_kills                 INTEGER,
    c1v1_count                   INTEGER,
    c1v1_wins                    INTEGER,
    match_1v1_win_rate           REAL,
    c1v2_count                   INTEGER,
    c1v2_wins                    INTEGER,
    match_1v2_win_rate           REAL,
    
    -- utility / flash
    utility_count                INTEGER,
    utility_successes            INTEGER,
    utility_enemies              INTEGER,
    utility_damage               REAL,
    utility_usage_per_round      REAL,
    utility_damage_per_round     REAL,      -- "Utility Damage per Round in a Match"
    utility_success_rate         REAL,      -- "Utility Success Rate per Match"
    utility_damage_success_rate  REAL,      -- "Utility Damage Success Rate per Match"
    
    flash_count                  INTEGER,
    flash_successes              INTEGER,
    flash_success_rate           REAL,      -- "Flash Success Rate per Match"
    enemies_flashed              INTEGER,
    flashes_per_round            REAL,      -- "Flashes per Round in a Match"
    enemies_flashed_per_round    REAL,      -- "Enemies Flashed per Round in a Match"
    
    -- broń specjalna
    sniper_kills                 INTEGER,
    sniper_kill_rate_per_round   REAL,
    sniper_kill_rate_per_match   REAL,
    pistol_kills                 INTEGER,
    knife_kills                  INTEGER,
    zeus_kills                   INTEGER,
    
    -- polisa ubezpieczeniowa: pełny surowy JSON z API
    raw_stats_json               TEXT CHECK(raw_stats_json IS NULL OR json_valid(raw_stats_json)),
    
    PRIMARY KEY (player_id, match_id),
    FOREIGN KEY (match_id) REFERENCES collected_matches(match_id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

-- Indeksy pod szybkie JOINY i filtrowanie
CREATE INDEX IF NOT EXISTS idx_pms_match ON player_match_stats(match_id);
CREATE INDEX IF NOT EXISTS idx_pms_player ON player_match_stats(player_id);


-- tabela przechowująca forma historyczną zawodników przed analizowanym meczem
-- Tabela różni się od player_match_stats tym, że zawiera mecze archiwalne sprzed okresu monitoringu
CREATE TABLE IF NOT EXISTS player_history (
    player_id      TEXT NOT NULL,
    match_id       TEXT NOT NULL,
    map            TEXT,
    rounds         INTEGER,
    result         INTEGER,
    kills          INTEGER,
    deaths         INTEGER,
    assists        INTEGER,
    kd_ratio       REAL,
    kr_ratio       REAL,
    adr            REAL,
    headshots_pct  REAL,
    mvps           INTEGER,
    finished_at    INTEGER NOT NULL,
    final_score    INTEGER,      
    damage         INTEGER,      
    headshots      INTEGER,      -- liczba, wartość bezwzględna (nie %)
    double_kills   INTEGER,      
    triple_kills   INTEGER,      
    quadro_kills   INTEGER,      
    penta_kills    INTEGER,      
    competition_id TEXT,         -- żeby liczyć formę tylko z kolejki 5v5
    PRIMARY KEY (player_id, match_id),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_ph_player_time ON player_history(player_id, finished_at);


-- spis meczów historycznych (ostatnie 'x' spotkań każdego gracza przed rozpoczęciem meczu docelowego).
-- pełne składy meczów pobieraj z history_rosters (złączenie po match_id).Sprawdza, na jakim poziomie były wcześniejsze mecze gracza.
CREATE TABLE IF NOT EXISTS history_context (
    player_id       TEXT NOT NULL,
    match_id        TEXT NOT NULL,
    finished_at     INTEGER NOT NULL,   -- Czas zakończenia meczu 
    skill_level     INTEGER,            -- Poziom gracza w trakcie tego meczu
    team_avg_level  REAL,               -- Średni poziom drużyny gracza 
    opp_avg_level   REAL,               -- Średni poziom przeciwników 
    competition_id  TEXT,               

    PRIMARY KEY (player_id, match_id),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

-- Optymalizacja okna czasowego formy gracza (np. ostatnie 10 meczy przed meczem docelowym)
CREATE INDEX IF NOT EXISTS idx_hc_player_time ON history_context(player_id, finished_at);


-- Pełne składy (10 graczy) spotkań archiwalnych pobieranych w procesie track.py.
-- Sprawdza, czy gracze z obecnego meczu grali już wcześniej razem w jednej drużynie i jak często razem wygrywali.
CREATE TABLE IF NOT EXISTS history_rosters (
    match_id     TEXT NOT NULL,
    player_id    TEXT NOT NULL,
    team         TEXT NOT NULL CHECK(team IN ('faction1', 'faction2')),
    skill_level  INTEGER,                        -- poziom z chwili meczu; 0 z API zapisywane jako NULL
    won          INTEGER CHECK(won IN (0, 1)),   -- 1 = drużyna gracza wygrała ten mecz
    finished_at  INTEGER NOT NULL,               -- powtórzone z meczu, żeby filtrować po czasie bez złączeń
    PRIMARY KEY (match_id, player_id)
) WITHOUT ROWID;


-- Archiwum migawek statystyk kariery gracza (lifetime) pobieranych bezpośrednio po meczu.
-- Umożliwia odtworzenie profilu stylu gry (granaty, snajperka, clutche) sprzed rozpoczęcia spotkania 
-- poprzez odjęcie statystyk rozegranego meczu od zagregowanej sumy z profilu.
CREATE TABLE IF NOT EXISTS lifetime_snapshots (
    player_id   TEXT NOT NULL,
    fetched_at  INTEGER NOT NULL,           -- kiedy pobrano 
    matches     INTEGER,                    -- lifetime "Matches" w chwili pobrania
    stats_json  TEXT NOT NULL CHECK(json_valid(stats_json)),
    match_id    TEXT NOT NULL DEFAULT '',   -- match_id = mecz, po którym track.py zrobił migawkę 
    PRIMARY KEY (player_id, fetched_at, match_id)
);
-- Indeks wspierający wyszukiwanie migawek powiązanych z konkretnym spotkaniem
CREATE INDEX IF NOT EXISTS idx_ls_match ON lifetime_snapshots(match_id);

-- kolejka zadań dla track.py. Mecz czeka, aż API zwróci statystyki,
-- potem track.py pobiera profile i lifetime wszystkich 10 graczy.
-- Tabela zapobiega utracie danych w razie restartu skryptu lub błędu sieci.
CREATE TABLE IF NOT EXISTS tracker_queue (
    match_id      TEXT PRIMARY KEY NOT NULL,
    finished_at   INTEGER NOT NULL,          -- Czas zakończenia meczu (baza do odliczenia kilku minut opóźnienia)
    detected_at   INTEGER NOT NULL,          -- Czas wykrycia meczu 
    detected_by   TEXT,                      -- ID śledzonego gracza
    status        TEXT NOT NULL DEFAULT 'WAITING' CHECK(status IN ('WAITING', 'DONE', 'SKIPPED', 'FAILED')), 
    attempts      INTEGER NOT NULL DEFAULT 0,-- Liczba prób pobrania (zabezpieczenie przed zacięciem na jednym meczu)
    note          TEXT,                      -- Notatka: powód pominięcia (SKIPPED) lub treść błędu (FAILED)
    processed_at  INTEGER                    -- Kiedy faktycznie pobrano dane i zapisano do bazy
);

-- Przyspiesza pobieranie oczekujących meczów posortowanych od najstarszych
CREATE INDEX IF NOT EXISTS idx_tq_status ON tracker_queue(status, finished_at);

