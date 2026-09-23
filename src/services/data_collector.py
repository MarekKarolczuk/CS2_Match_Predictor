import json
import time
from src.db.db_manager import DBManager
from src.etl.parsers import parse_match_details
from src.api.faceit_client import (
    get_player_by_nickname,
    get_player_by_player_id,
    get_player_match_stats,
    get_player_history,
    get_player_lifetime_stats,
    get_match_details,
    get_match_stats
)
# --- KONFIGURACJA ZAPYTAŃ API ---
MAX_RETRIES = 3
BACKOFF_FACTOR = 2
# wait_time = BACKOFF_FACTOR ** attempt, Czas oczekiwania rośnie wykładniczo: dla MAX_RETRIES=3 daje próby po 1s, 2s i 4s

def update_players_cache(nickname: str, db: DBManager) -> bool:
    """
    Pobiera profil gracza z API FACEIT i zapisuje go w tabeli players_cache.
    Zwraca True w przypadku sukcesu, False w przypadku błędu lub braku gracza.
    """
    player_data = None
    
    for attempt in range(MAX_RETRIES):
        player_data = get_player_by_nickname(nickname)
        if player_data:
            break  
            
        wait_time = BACKOFF_FACTOR ** attempt
        print(f"Błąd API dla gracza {nickname}. Ponawiam za {wait_time}s (próba {attempt + 1}/{MAX_RETRIES})...")
        time.sleep(wait_time)

    if not player_data:
        print(f"Ostatecznie brak danych dla gracza {nickname}.")
        return False
    
    # Ekstrakcja kluczowych metadanych profilu
    player_id = player_data.get("player_id")
    country = player_data.get("country")
    
    # Ekstrakcja statystyk CS2 
    games = player_data.get("games", {})
    cs2_stats = games.get("cs2", {})
    skill_level = cs2_stats.get("skill_level")
    elo = cs2_stats.get("faceit_elo")
    
    # Serializacja pełnej odpowiedzi API do formatu tekstowego
    stats_json = json.dumps(player_data)
    
    # Zapis do bazy 
    query = """
        INSERT OR REPLACE INTO players_cache 
        (player_id, nickname, country, skill_level, elo, stats_json)
        VALUES (?, ?, ?, ?, ?, ?)
    """
    db.execute_write(query, (player_id, nickname, country, skill_level, elo, stats_json))
    
    print(f"Zapisano gracza {nickname} (LVL: {skill_level}, ELO: {elo}) w bazie.")
    return True



def update_collected_matches(player_id: str, db: DBManager, limit: int = 5) -> bool:
    """
    Pobiera, weryfikuje i zapisuje historię meczów gracza do tabeli collected_matches.

    Pobiera szczegóły i statystyki z API FACEIT, deleguje ekstrakcję do parse_match_details
    (co eliminuje fałszywe zera w poziomach umiejętności) i zapisuje rekordy do SQLite.
    """
    history_data = get_player_history(player_id, limit)
    
    if not history_data or "items" not in history_data:
        print(f"Brak historii dla gracza {player_id}.")
        return False
        
    matches = history_data.get("items", [])
    
    # 2d. Zapytanie z 26 kolumnami i 26 znakami ? (dodano raw_stats_json na końcu)
    query = """
        INSERT OR IGNORE INTO collected_matches (
            match_id, game_mode, competition_type, region, map, 
            started_at, finished_at, winner_team, calculate_elo, 
            f1_score, f2_score, map_pick_team, 
            f1_win_probability, f1_rating, f1_avg_skill_level, 
            f1_min_skill_level, f1_max_skill_level, f1_premade, 
            f2_win_probability, f2_rating, f2_avg_skill_level, 
            f2_min_skill_level, f2_max_skill_level, f2_premade, 
            raw_json, raw_stats_json
        ) VALUES (
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?
        )
    """
    saved_count = 0

    for match in matches:
        match_id = match.get("match_id")

        # Wstępny filtr statusu (oszczędza 2 zapytania HTTP na mecz anulowany/trwający)
        results = match.get("results", {})
        winner = results.get("winner")
        status = str(match.get("status", "")).upper()

        if status != "FINISHED" or winner not in ("faction1", "faction2"):
            print(f"Pominięto {match_id} (status: {status}, winner: {winner}).")
            continue

        started_at = match.get("started_at")
        finished_at = match.get("finished_at")
        if not started_at or not finished_at:
            continue

        # Pobranie details z mechanizmem retry
        details = None
        for attempt in range(MAX_RETRIES):
            details = get_match_details(match_id)
            if details:
                break
            wait_time = BACKOFF_FACTOR ** attempt  
            print(f"Brak danych dla {match_id}. Retry za {wait_time}s ({attempt + 1}/{MAX_RETRIES})...")
            time.sleep(wait_time)
            
        if not details:
            print(f"Pominięto {match_id} brak odpowiedzi po {MAX_RETRIES} próbach.")
            continue

        # 2b. Pobranie match_stats od razu (potrzebne do premade i raw_stats_json)
        match_stats = get_match_stats(match_id)

        # 2c. Przekazanie do przetestowanego parsera z obsługą fail-fast
        try:
            parsed = parse_match_details(details, history_item=match, match_stats=match_stats)
        except ValueError as e:
            print(f"Pominięto mecz {match_id}: {e}")
            continue

        # 2e. Przekazanie pól bezpośrednio z obiektu CollectedMatch (dokładnie 26 wartości)
        params = (
            parsed.match_id,
            parsed.game_mode,
            parsed.competition_type,
            parsed.region,
            parsed.map,
            parsed.started_at,
            parsed.finished_at,
            parsed.winner_team,
            parsed.calculate_elo,
            parsed.f1_score,
            parsed.f2_score,
            parsed.map_pick_team,
            parsed.f1_win_probability,
            parsed.f1_rating,
            parsed.f1_avg_skill_level,
            parsed.f1_min_skill_level,
            parsed.f1_max_skill_level,
            parsed.f1_premade,
            parsed.f2_win_probability,
            parsed.f2_rating,
            parsed.f2_avg_skill_level,
            parsed.f2_min_skill_level,
            parsed.f2_max_skill_level,
            parsed.f2_premade,
            parsed.raw_json,
            parsed.raw_stats_json,
        )

        db.execute_write(query, params)
        saved_count += 1

    print(f"Zapisano {saved_count} meczów dla {player_id}.")
    return True
