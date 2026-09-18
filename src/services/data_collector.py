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
# wait_time = BACKOFF_FACTOR ** attempt np. 3* maxRetries = 3, BACKOFF_FACTOR = 2 daje kolejno: 1s, 2s, 4s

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
    Pobiera historię meczów i ich detale. 

    """
    
    # Pobranie danych z endpointu historycznego
    history_data = get_player_history(player_id, limit)
    
    if not history_data or "items" not in history_data:
        print(f"Brak historii dla gracza {player_id}.")
        return False
        
    matches = history_data.get("items", [])
    
    # Zapytanie UPSERT zabezpieczające bazę przed duplikatami
    query = """
        INSERT OR IGNORE INTO collected_matches 
        (match_id, map, started_at, finished_at, winner_team, f1_score, f2_score, 
         map_pick_team, f1_win_probability, f1_rating, f1_avg_skill_level, f1_min_skill_level, 
         f1_max_skill_level, f2_win_probability, f2_rating, f2_avg_skill_level, f2_min_skill_level, 
         f2_max_skill_level, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    
    for match in matches:
        match_id = match.get("match_id")
        
        # ochrona przed rate-limitami API
        details = None
        for attempt in range(MAX_RETRIES):
            details = get_match_details(match_id)
            if details:
                break
            wait_time = BACKOFF_FACTOR ** attempt  
            print(f"Rate-limit API dla {match_id}. Retry za {wait_time}s ({attempt + 1}/{MAX_RETRIES})...")
            time.sleep(wait_time)
            
        if not details:
            print(f"Pominięto {match_id} (Timeout API).")
            continue
            
        # wyciąganie wybranej mapy z procesu Veto
        map_name = "unknown"
        try:
            # W API FACEIT 'pick' to lista tekstowa, np. ["de_vertigo"]
            picked_list = details.get("voting", {}).get("map", {}).get("pick", [])
            if picked_list:
                map_name = picked_list[0]
        except (KeyError, IndexError, TypeError):
            map_name = "unknown"
                
        started_at = match.get("started_at")
        finished_at = match.get("finished_at")
        
        results = match.get("results", {})
        score = results.get("score", {})
        winner = results.get("winner")
        f1_score = score.get("faction1", 0)
        f2_score = score.get("faction2", 0)
        
        # Agregacja zagnieżdżonych struktur zespołowych 
        teams = details.get("teams", {})
        faction1 = teams.get("faction1", {})
        faction2 = teams.get("faction2", {})
        
        f1_stats = faction1.get("stats", {})
        f1_rating = f1_stats.get("rating")
        f1_win_probability = f1_stats.get("winProbability")
        
        f1_skill_data = f1_stats.get("skillLevel", {})
        f1_avg_skill = f1_skill_data.get("average")
        f1_min_skill = f1_skill_data.get("range", {}).get("min")
        f1_max_skill = f1_skill_data.get("range", {}).get("max")
        
        f2_stats = faction2.get("stats", {})
        f2_rating = f2_stats.get("rating")
        f2_win_probability = f2_stats.get("winProbability")
        
        f2_skill_data = f2_stats.get("skillLevel", {})
        f2_avg_skill = f2_skill_data.get("average")
        f2_min_skill = f2_skill_data.get("range", {}).get("min")
        f2_max_skill = f2_skill_data.get("range", {}).get("max")
        
        # Odkładam obliczanie wskaźników niestandardowych 
        map_pick_team = None 
        
        # Serializacja JSON: backup pełnej odpowiedzi API na dysk
        raw_json = json.dumps(details)
        
        # Transakcja 
        db.execute_write(query, (
            match_id, map_name, started_at, finished_at, winner, f1_score, f2_score,
            map_pick_team, f1_win_probability, f1_rating, f1_avg_skill, f1_min_skill, f1_max_skill,
            f2_win_probability, f2_rating, f2_avg_skill, f2_min_skill, f2_max_skill, raw_json
        ))

    print(f"Zapisano {len(matches)} meczów dla {player_id}.")
    return True
