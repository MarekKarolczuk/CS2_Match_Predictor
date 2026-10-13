# skrypt do testowania funkcji z faceit_api_client.py i zapisywania wyników w plikach JSON w folderze tests/test_data
# python -m tests.test_data.generate_fixtures
import os
import json
# import funckji z faceit_api_client.py
from src.collect.faceit_api_client import (
    get_player_by_nickname,
    get_player_by_player_id,
    get_player_match_stats,
    get_player_history,
    get_player_lifetime_stats,
    get_match_details,
    get_match_stats
)


def save_json(data: dict, filename: str) -> None:
    """funkcja, która zapisuje słownik do pliku JSON w folderze tests/test_data."""
    if not data:
        print(f"Brak danych do zapisania w {filename}. Zwrócono None.")
        return
        
    output_dir = os.path.join("tests", "test_data")
    os.makedirs(output_dir, exist_ok=True)
    
    filepath = os.path.join(output_dir, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    print(f"Zapisano plik: {filepath}")



def main() -> None:
    nickname = 'Marazo'
    player_id = '289ed495-bab4-48c3-a152-ac0d9ed9b16f'  
    match_id = '1-48db4065-bc9b-48fb-ba66-6707a8986794'

    # 1. Profil -> po nicku 
    # kluczowe dane: player_id, country, faceit_elo, skill_level, friends_ids, activated_at
    save_json(get_player_by_nickname(nickname), "1_player_by_nickname.json")

    # 2. Profil -> po player_id 
    # kluczowe dane: player_id, country, faceit_elo, skill_level, friends_ids, activated_at
    save_json(get_player_by_player_id(player_id), "2_player_by_id.json")

    # 3. Statystyki ogólne z całej historii gracza średnie statystyki z wszystkich meczów i statystyki z podziałem na mapy 
    save_json(get_player_lifetime_stats(player_id), "3_player_lifetime_stats.json")

    # 4. Historia 'x' ostatnich meczów -> po player_id 
    # kluczowe dane: match_id, game_mode, player-id, skill_level(przed rospoczęciem meczu), started_at, finished_at, result 
    save_json(get_player_history(player_id, limit=5), "4_player_history.json")

    # 5. Szczegóły konkretnego meczu (lobby) -> po match_id
    # kluczowe dane:
    # leader(osoba odpowiedzialna za banowanie map oraz wyboru strony w trakcie meczu), 
    # player_id, membership(czy ktos płaci za premium), stats, winProbability(oparty na podstawie roznicy elo obu drużyn), range, rating, 
    # pick(wybrana mapa), started_at, finished_at, results, 
    save_json(get_match_details(match_id), "5_match_details.json")

    # 6. Statystyki zabójstw z konkretnego meczu -> po match_id
    # poszczegolne szczegołowe dane o każdym graczu w meczu 
    save_json(get_match_stats(match_id), "6_match_stats.json")

    # 7. Pobieranie statystyk gracza z X ostatnich meczów
    # szczegółowe dane zawodnika o każdym meczu w którym brał udział gracz
    save_json(get_player_match_stats(player_id, limit=5), "7_player_match_stats.json")
 


if __name__ == "__main__":
    main()