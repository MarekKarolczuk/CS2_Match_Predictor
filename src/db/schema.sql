-- =====================================================================
--   STREFA 1: cache "live" 
--   STREFA 2: point-in-time store 
-- =====================================================================
-- WAŻNE: Po każdym połączeniu z bazą SQLite wykonaj: PRAGMA foreign_keys = ON;

-- ════════ STREFA 1: CACHE LIVE ════════

-- Przechowuje profile graczy i ich aktualne statystyki,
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

-- Bufor dla konkretnych meczów z API. Zapobiega ponownemu pobieraniu
CREATE TABLE IF NOT EXISTS matches_cache (
    match_id      TEXT PRIMARY KEY NOT NULL,
    map           TEXT NOT NULL,
    status        TEXT NOT NULL CHECK(status IN ('ONGOING', 'READY', 'FINISHED', 'ABORTED', 'CANCELLED')),            -- ONGOING / READY / FINISHED /...
    team_a_json   TEXT CHECK(team_a_json IS NULL OR json_valid(team_a_json)),            -- skład A z walidacją JSON
    team_b_json   TEXT CHECK(team_b_json IS NULL OR json_valid(team_b_json)),            -- skład B z walidacją JSON
    winner        TEXT CHECK(winner IS NULL OR winner IN ('faction1', 'faction2')),      -- 'faction1','faction2',NULL
    finished_at   INTEGER,                                                               -- (NULL gdy trwa)
    cached_at     INTEGER DEFAULT (CAST(strftime('%s', 'now') AS INTEGER))
);

-- Zapisuje historię wpisywanych nicków przez użytkownika (np. w aplikacji GUI),
-- pozwala na szybkie ładowanie ostatnio wyszukiwanych profili.
CREATE TABLE IF NOT EXISTS search_history (
    nickname      TEXT PRIMARY KEY NOT NULL,
    searched_at   INTEGER DEFAULT (CAST(strftime('%s', 'now') AS INTEGER))
);

-- Tablica rejestracyjna graczy, których system aktywnie "obserwuje".
-- Kolumna `last_seen_match` pozwala wykryć, czy gracz zagrał nowy mecz 
-- od momentu ostatniego sprawdzenia przez system.
CREATE TABLE IF NOT EXISTS tracked_players (
    player_id        TEXT PRIMARY KEY NOT NULL,
    nickname         TEXT NOT NULL,
    last_seen_match  TEXT,         -- ostatni znany match_id (wykrycie nowego)
    added_at         INTEGER DEFAULT (CAST(strftime('%s', 'now') AS INTEGER)),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

-- Algorytm przeszukiwania wszerz trzymany w bazie, by zbieranie danych 
-- było wznowialne w przypadku awarii skryptu lub przerwania połączenia.
-- Flaga `processed=0` oznacza gracza czekającego w kolejce do pobrania jego historii.
CREATE TABLE IF NOT EXISTS crawl_players (
    player_id     TEXT PRIMARY KEY NOT NULL,
    nickname      TEXT NOT NULL,
    processed     INTEGER DEFAULT 0 NOT NULL CHECK(processed IN (0, 1)),   -- 0 = w kolejce, 1 = historia już pobrana
    discovered_at INTEGER DEFAULT (CAST(strftime('%s', 'now') AS INTEGER)),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);
-- Indeks kompozytowy dla szybszego pobierania kolejki wg czasu
CREATE INDEX IF NOT EXISTS idx_crawl_queue ON crawl_players (processed, discovered_at);

-- Powiązania między graczami (znajomi)
CREATE TABLE IF NOT EXISTS player_friends (
    player_id TEXT NOT NULL,
    friend_id TEXT NOT NULL,
    PRIMARY KEY (player_id, friend_id),
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

-- Indeks przyspieszający wyszukiwanie w drugą stronę
CREATE INDEX IF NOT EXISTS idx_friend ON player_friends(friend_id);


-- ═══════════════════════════════════════════════════════════════════════
-- ════════ STREFA 2: POINT-IN-TIME STORE (trening, anty-leakage) ════════
-- ═══════════════════════════════════════════════════════════════════════

-- Kręgosłup: lista zebranych, ZAKOŃCZONYCH meczów.
CREATE TABLE IF NOT EXISTS collected_matches (
    match_id              TEXT PRIMARY KEY NOT NULL,
    game_mode             TEXT NOT NULL,       -- np. "5v5", "1v1", "2v2"
    competition_type      TEXT,               -- np. "matchmaking", "hub", "championship"
    region                TEXT,               -- np. "EU", "NA"
    map                   TEXT NOT NULL,
    started_at            INTEGER NOT NULL,   -- Czas rozpoczęcia (ważny do time-split)
    finished_at           INTEGER NOT NULL,   -- Czas zakończenia (klucz do anty-leakage)
    winner_team           TEXT NOT NULL CHECK(winner_team IN ('faction1', 'faction2')),      -- 'faction1' lub 'faction2'
    calculate_elo         INTEGER CHECK(calculate_elo IN (0, 1)),   -- czy mecz liczy się do ELO

    -- Wyniki końcowe
    f1_score              INTEGER NOT NULL,            -- Ilość wygranych rund Frakcji 1 (np. 13)
    f2_score              INTEGER NOT NULL,            -- Ilość wygranych rund Frakcji 2 (np. 10)
    map_pick_team         TEXT,               -- Która drużyna wybrała mapę w Veto (może być NULL)

    -- Statystyki przedmeczowe (Frakcja 1)
    f1_win_probability    REAL,               -- np. 0.52
    f1_rating             INTEGER,            -- Średnie ELO drużyny (np. 1799)
    f1_avg_skill_level    REAL,               -- Średni poziom drużyny (REAL dla precyzyjnej średniej, np. 8.4)
    f1_min_skill_level    INTEGER,            -- Minimalny poziom w drużynie (np. 5)
    f1_max_skill_level    INTEGER,            -- Maksymalny poziom w drużynie (np. 10)
    f1_premade            INTEGER CHECK(f1_premade IN (0, 1)), 

    -- Statystyki przedmeczowe (Frakcja 2)
    f2_win_probability    REAL,               -- np. 0.48
    f2_rating             INTEGER,            -- Średnie ELO drużyny (np. 1768)
    f2_avg_skill_level    REAL,
    f2_min_skill_level    INTEGER,
    f2_max_skill_level    INTEGER,
    f2_premade            INTEGER CHECK(f2_premade IN (0, 1)),

    -- Polisa ubezpieczeniowa
    raw_json              TEXT CHECK(raw_json IS NULL OR json_valid(raw_json)),
    raw_stats_json        TEXT CHECK(raw_stats_json IS NULL OR json_valid(raw_stats_json))
);

-- Indeksy czasowe dla Time-Series Split (wymóg przy walidacji modeli predykcyjnych)
CREATE INDEX IF NOT EXISTS idx_matches_time ON collected_matches(finished_at);
CREATE INDEX IF NOT EXISTS idx_cm_started_at ON collected_matches(started_at);


-- Tabela łącznikowa (many-to-many). Kto w jakiej drużynie grał.
CREATE TABLE IF NOT EXISTS match_rosters (
    match_id      TEXT NOT NULL,
    player_id     TEXT NOT NULL,
    team          TEXT NOT NULL CHECK(team IN ('faction1', 'faction2')),     
    membership    TEXT, 
    skill_level   INTEGER,   -- Poziom FACEIT w momencie meczu 
    elo_before     INTEGER,   -- ELO przed meczem
    is_leader     INTEGER CHECK(is_leader IN (0, 1)),   -- czy kapitan drużyny
    PRIMARY KEY (match_id, player_id),
    FOREIGN KEY (match_id) REFERENCES collected_matches(match_id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players_cache(player_id) ON DELETE CASCADE
);

-- Indeksy optymalizujące JOINy
CREATE INDEX IF NOT EXISTS idx_roster_player ON match_rosters(player_id);
CREATE INDEX IF NOT EXISTS idx_roster_match ON match_rosters(match_id);


-- Punktowe statystyki gracza w obrębie danego meczu.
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



-- Tabela przechowująca zmaterializowane (gotowe do wejścia w model) macierze cech.
CREATE TABLE IF NOT EXISTS training_features (
    match_id      TEXT PRIMARY KEY NOT NULL,
    features_json TEXT NOT NULL CHECK(json_valid(features_json)),
    label         INTEGER NOT NULL CHECK(label IN (0, 1)),   -- 1 = faction1 wygrała, 0 = faction2 wygrała
    FOREIGN KEY (match_id) REFERENCES collected_matches(match_id) ON DELETE CASCADE
);