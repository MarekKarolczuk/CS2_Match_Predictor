import json
import time
from src.db.db_manager import DBManager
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

    Dla każdego zakończonego meczu pobiera szczegóły oraz statystyki rund z API FACEIT, 
    odrzuca spotkania przerwane/anulowane, wyciąga metadane (tryb, region, veto mapy) 
    oraz agreguje parametry obu frakcji (rating, skill level, status premade). 
    Zapisuje przetworzony rekord wraz z surowym backupem JSON do bazy SQLite.
    """
    
    # Pobranie danych z endpointu historycznego
    history_data = get_player_history(player_id, limit)
    
    if not history_data or "items" not in history_data:
        print(f"Brak historii dla gracza {player_id}.")
        return False
        
    matches = history_data.get("items", [])
    
    # Zapytanie zabezpieczające bazę przed duplikatami
    query = """
        INSERT OR IGNORE INTO collected_matches 
        (match_id, game_mode, competition_type, region, map, started_at, finished_at, 
         winner_team, calculate_elo, f1_score, f2_score, map_pick_team, 
         f1_win_probability, f1_rating, f1_avg_skill_level, f1_min_skill_level, f1_max_skill_level, f1_premade, 
         f2_win_probability, f2_rating, f2_avg_skill_level, f2_min_skill_level, f2_max_skill_level, f2_premade, 
         raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    saved_count = 0

    for match in matches:
        match_id = match.get("match_id")

        # Filtrowanie meczów przerwanych / anulowanych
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

        #ponowienie, gdy klient zwrócił None (404/błąd); 429 obsługuje sam klient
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

        game_mode = match.get("game_mode") or "5v5"  # zabezpieczenie (fallback) przed błędem bazy danych
        competition_type = details.get("competition_type")
        region = details.get("region")
        
        raw_calc_elo = details.get("calculate_elo")
        if raw_calc_elo is None:
            calculate_elo = None
        else:
            calculate_elo = 1 if raw_calc_elo else 0
       
        # wyciąganie wybranej mapy z procesu Veto
        map_name = "unknown"
        try:
            # W API FACEIT 'pick' to lista tekstowa, np. ["de_vertigo"]
            picked_list = details.get("voting", {}).get("map", {}).get("pick", [])
            if picked_list:
                map_name = picked_list[0]
        except (KeyError, IndexError, TypeError):
            map_name = "unknown"


        score = results.get("score", {})
        f1_score = score.get("faction1", 0)
        f2_score = score.get("faction2", 0)
        
        teams = details.get("teams", {})
        faction1 = teams.get("faction1", {})
        faction2 = teams.get("faction2", {})
        
        f1_stats = faction1.get("stats", {})
        f1_rating = f1_stats.get("rating")
        f1_win_probability = f1_stats.get("winProbability")
        
        f1_skill_data = f1_stats.get("skillLevel", {}) # UWAGA: stats.skillLevel bywa 0, gdy gracz w drużynie ma ukryte ELO (np. nie rozegrał jeszcze 10 meczów)
        f1_avg_skill = f1_skill_data.get("average")
        f1_min_skill = f1_skill_data.get("range", {}).get("min")
        f1_max_skill = f1_skill_data.get("range", {}).get("max")
        
        f2_stats = faction2.get("stats", {})
        f2_rating = f2_stats.get("rating")
        f2_win_probability = f2_stats.get("winProbability")
        
        f2_skill_data = f2_stats.get("skillLevel", {}) # UWAGA: stats.skillLevel bywa 0, gdy gracz w drużynie ma ukryte ELO (np. nie rozegrał jeszcze 10 meczów)
        f2_avg_skill = f2_skill_data.get("average")
        f2_min_skill = f2_skill_data.get("range", {}).get("min")
        f2_max_skill = f2_skill_data.get("range", {}).get("max")

        # Pobieranie f1_premade i f2_premade z /stats
        f1_premade = None
        f2_premade = None
        f1_id = faction1.get("faction_id")
        f2_id = faction2.get("faction_id")

        match_stats = get_match_stats(match_id)
        if match_stats:
            rounds = match_stats.get("rounds", [])
            if rounds:
                teams_in_stats = rounds[0].get("teams", [])
                for t in teams_in_stats:
                    t_id = t.get("team_id")
                    premade_val = 1 if t.get("premade") else 0
                    if t_id == f1_id:
                        f1_premade = premade_val
                    elif t_id == f2_id:
                        f2_premade = premade_val
        
        # brak źródła w API (voting nie zawiera historii veto)- mozliwe, że zawsze na None, ale zostawiłem wrazie 'W'
        map_pick_team = None 
        
        # Serializacja JSON: backup pełnej odpowiedzi API na dysk
        raw_json = json.dumps(details)
        
        # Zapis do bazy
        db.execute_write(query, (
            match_id, game_mode, competition_type, region, map_name, started_at, finished_at,
            winner, calculate_elo, f1_score, f2_score, map_pick_team,
            f1_win_probability, f1_rating, f1_avg_skill, f1_min_skill, f1_max_skill, f1_premade,
            f2_win_probability, f2_rating, f2_avg_skill, f2_min_skill, f2_max_skill, f2_premade,
            raw_json
        ))
        saved_count += 1

    print(f"Zapisano {saved_count} meczów dla {player_id}.")
    return True

