-- Baza ma dwie części:
-- 1. Stan bieżący (nadpisywany przy kolejnych pobraniach z API).
-- 2. Historia i migawki meczowe (zapisywane raz, zmieniają się tylko statusy kolejek).
-- Granica czasowa cech: mecze z historii muszą mieć finished_at < started_at.
-- Trening korzysta z części historycznej oraz z kraju i daty konta w players_cache.
-- Predykcja na żywo pobiera dane bezpośrednio z API.
-- PRAGMA foreign_keys = ON ustawia DBManager.transaction(), bo SQLite domyślnie nie sprawdza kluczy obcych.

-- Stan bieżący graczy

-- Obecny profil gracza służy jako cel kluczy obcych (FK) 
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

CREATE INDEX IF NOT EXISTS idx_tracked_poll ON tracked_players(active, last_polled_at);


--  Znajomi z profilu gracza, kolejne pobrania dopisują nowych
CREATE TABLE IF NOT EXISTS player_friends (
    player_id  TEXT NOT NULL,
    friend_id  TEXT NOT NULL,
    fetched_at INTEGER,          -- kiedy pobrano profil z tą znajomością
    PRIMARY KEY (player_id, friend_id),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_friend ON player_friends(friend_id);


-- Dane historyczne i migawki meczowe

-- lista zebranych, zakończonych meczów ogólne statystyki drużyn bez podziałów na konkretnych graczy tylko na drużyny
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


CREATE INDEX IF NOT EXISTS idx_cm_started_at ON collected_matches(started_at);
CREATE INDEX IF NOT EXISTS idx_matches_time ON collected_matches(finished_at);
CREATE INDEX IF NOT EXISTS idx_cm_history_status ON collected_matches(history_status);


-- Składy meczów (10 graczy na mecz) i stan migawek
CREATE TABLE IF NOT EXISTS match_rosters (
    match_id          TEXT NOT NULL,
    player_id         TEXT NOT NULL,
    team              TEXT NOT NULL CHECK(team IN ('faction1', 'faction2')),
    membership        TEXT,      -- Typ konta FACEIT (np. "premium")
    skill_level       INTEGER,   -- Poziom FACEIT w chwili meczu (0 lvl to NULL)
    is_leader         INTEGER CHECK(is_leader IN (0, 1)),   --  1 to kapitan drużyny

    -- Rekonstrukcja stanu ELO sprzed meczu
    elo_after         INTEGER,   -- ELO z profilu po meczu (!!! zawiera wynik meczu, NIE UŻYWAĆ w cechach ML !!!)
    elo_before        INTEGER,   -- ELO sprzed meczu (estymowane/szacowane z delty drużyny, dostępne dla wszystkich 10 graczy),ale  zależy od wyniku, więc nie będzie cechą
    elo_before_exact  INTEGER,   -- Prawdziwe ELO z poprzedniej migawki (tylko śledzeni gracze, dzieki temu mogę zweryfikować błąd estymacji)

    -- Integralność migawek
    snapshot_at       INTEGER,   -- Znacznik czasu pobrania profilu po meczu
    snapshot_ok       INTEGER CHECK(snapshot_ok IN (0, 1)),  -- 1 = gracz nie grał nic po tym meczu (migawka spójna)
                                                             -- 0 = gracz rozegrał kolejny mecz (!!! odrzuć cechy lifetime w ML !!!)

    PRIMARY KEY (match_id, player_id),
    FOREIGN KEY (match_id) REFERENCES collected_matches(match_id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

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


-- Mecze archiwalne graczy dociągane przez enrich_history.py do liczenia między innymi formy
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
    competition_id TEXT,         
    PRIMARY KEY (player_id, match_id),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_ph_player_time ON player_history(player_id, finished_at);


-- Poziom przeciwników i drużyny w meczach archiwalnych (pełne składy są w history_rosters)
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


-- Migawki lifetime pobierane po meczu. Stan przedmeczowy powstaje przez odjęcie badanego meczu
CREATE TABLE IF NOT EXISTS lifetime_snapshots (
    player_id   TEXT NOT NULL,
    fetched_at  INTEGER NOT NULL,           -- kiedy pobrano 
    matches     INTEGER,                    -- lifetime "Matches" w chwili pobrania
    stats_json  TEXT NOT NULL CHECK(json_valid(stats_json)),
    match_id    TEXT NOT NULL DEFAULT '',   -- match_id = mecz, po którym track.py zrobił migawkę 
    PRIMARY KEY (player_id, fetched_at, match_id)
);

CREATE INDEX IF NOT EXISTS idx_ls_match ON lifetime_snapshots(match_id);

-- Kolejka meczów czekających na pobranie pełnych statystyk i migawek w track.py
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

CREATE INDEX IF NOT EXISTS idx_tq_status ON tracker_queue(status, finished_at);

