# skrypty wysłające zapytania do faceit API
# https://docs.faceit.com/docs/data-api/data/

import logging
import os
import requests
import time
from dotenv import load_dotenv

# Wczytanie zmiennych środowiskowych z pliku .env
load_dotenv()
API_KEY = os.getenv("FACEIT_API_KEY")

BASE_URL = "https://open.faceit.com/data/v4"
TIMEOUT = 15  # sekundy; bez limitu zawieszone połączenie (np. po zmianie Wi-Fi) zatrzymałoby track.py bez żadnego błędu w logu

# logger zamiast print: komunikat trafia tam, gdzie ustawi go logging.basicConfig w main() (w track.py także do tracker.log)
logger = logging.getLogger(__name__)


def _make_request(url: str, params: dict = None, max_retries: int = 3)-> dict | None:
    """
    Globalna funkcja do odpytywania API z zabezpieczeniem przed nieskończoną pętlą.
    Limit zapytań (429), błąd serwera (5xx) i zerwane połączenie zwykle szybko mijają, więc funkcja czeka i próbuje
    jeszcze raz. 404 i pozostałe błędy od razu zwracają None: mecz bez szczegółów albo statystyk ponowi później kolejka w track.py.
    """
    wait_time = 60   # Czas oczekiwania w sekundach po otrzymaniu statusu 429 (Too Many Requests)
    short_wait = 10  # Czas oczekiwania po błędzie serwera (5xx) albo zerwanym połączeniu

    headers = {
        "Authorization": f"Bearer {API_KEY}"
    }

    # Próbujemy maksymalnie 'max_retries' 'x' razy
    for attempt in range(max_retries):
        try:
            response = requests.get(url, headers=headers, params=params, timeout=TIMEOUT)

            if response.status_code == 200:
                return response.json()

            elif response.status_code == 429:
                logger.warning(f"Ostrzeżenie (429): Limit API. Czekam {wait_time}s... (Próba {attempt + 1}/{max_retries})")
                time.sleep(wait_time)
                continue  # Wraca na górę pętli for, dopóki nie skończą się próby

            elif response.status_code >= 500:
                # bez ponowienia krótka awaria FACEIT zużyłaby w kilka sekund wszystkie próby meczu w tracker_queue (FAILED)
                logger.warning(f"Błąd serwera FACEIT {response.status_code}. Czekam {short_wait}s... (Próba {attempt + 1}/{max_retries})")
                time.sleep(short_wait)
                continue

            elif response.status_code in (401, 403):
                logger.error(f"Błąd krytyczny: brak dostępu do API ({response.status_code}), sprawdź FACEIT_API_KEY w pliku .env.")
                return None  # Przerywa funkcję i pętlę

            elif response.status_code == 404:
                return None  # Przerywa funkcję i pętlę

            else:
                logger.error(f"Nieoczekiwany błąd {response.status_code}: {response.text}")
                return None  # Przerywa funkcję i pętlę

        except requests.exceptions.RequestException as e:
            # brak internetu, przekroczony TIMEOUT albo zerwane połączenie
            logger.warning(f"Błąd połączenia z API: {e}. Czekam {short_wait}s... (Próba {attempt + 1}/{max_retries})")
            time.sleep(short_wait)

    # Jeśli pętla for przeszła 'x' razy i nie zwróciła 200, kod dotrze tutaj.
    # Czekanie po ostatniej nieudanej próbie działa jak przerwa przed następnym zapytaniem trackera
    logger.error(f"Błąd krytyczny: {max_retries} nieudane próby, przerywam zapytanie {url}")
    return None
    
# Pobieranie danych z endpointów 

def get_player_by_nickname(nickname: str) -> dict | None:
    """
    [Retrieve player details]

    Pobiera dane gracza z gry cs2 po jego nicku za pomocą endpointu /players.
    """
    url = f"{BASE_URL}/players"
    params = {
        "nickname": nickname,
        "game": "cs2"
    }
    
    return _make_request(url, params=params)


def get_player_by_player_id(player_id: str) -> dict | None:
    """
    [Retrieve player details]

    Pobiera dane gracza z Faceit po jego unikalnym player ID. 
    Zwraca wszystkie dostępne informacje o graczu, w tym informacje o różnych grach.
    """
    url = f"{BASE_URL}/players/{player_id}"
    
    return _make_request(url)


def get_player_match_stats(player_id: str, limit: int = 20, offset: int = 0, from_timestamp: int = None, to_timestamp: int = None) -> dict | None:
    """
    [Retrieve statistics of a player for a given amount of matches]

    Pobiera statystyki gracza z X ostatnich meczów.
    Pozwala filtrować wyniki w zadanym przedziale czasowym (from_timestamp, to_timestamp) 
    w milisekundach (epoch milliseconds), co zapobiega zjawisku Data Leakage.
    """
    # Szybka walidacja zakresów z dokumentacji FACEIT
    if not (1 <= limit <= 100):
        raise ValueError("Parametr 'limit' musi mieścić się w zakresie od 1 do 100.")
    if not (0 <= offset <= 200):
        raise ValueError("Parametr 'offset' musi mieścić się w zakresie od 0 do 200.")
    
    url = f"{BASE_URL}/players/{player_id}/games/cs2/stats"
    
    params = {
        "limit": limit,
        "offset": offset
    }
    
    # Dodajemy filtr początkowy (jeśli podano)
    if from_timestamp:
        params["from"] = from_timestamp
        
    # Dodajemy filtr końcowy (jeśli podano)
    if to_timestamp:
        params["to"] = to_timestamp
        
    return _make_request(url, params=params)


def get_player_history( player_id: str, limit: int = 20, offset: int = 0, from_timestamp: int = None, to_timestamp: int = None) -> dict | None:
    """
    [Retrieve all matches of a player]
    
    Pobiera historię wszystkich meczów gracza w CS2.
    Pozwala filtrować wyniki w zadanym przedziale czasowym za pomocą timestampów
    """
    url = f"{BASE_URL}/players/{player_id}/history"
    
    params = {
        "game": "cs2",
        "limit": limit,
        "offset": offset
    }
    
    if from_timestamp:
        params["from"] = from_timestamp
    if to_timestamp:
        params["to"] = to_timestamp
        
    return _make_request(url, params=params)


def get_player_lifetime_stats(player_id: str) -> dict | None:
    """
   [Retrieve statistics of a player]
    
    Pobiera całościowe, zagregowane statystyki gracza (lifetime) oraz 
    statystyki z podziałem na mapy (segments) w CS2.
    """
    
    url = f"{BASE_URL}/players/{player_id}/stats/cs2"
    
    return _make_request(url)


def get_match_details(match_id: str) -> dict | None:
    """
    [Retrieve match details]
    
    Pobiera szczegółowe informacje o meczu po jego unikalnym match ID.
    """
    url = f"{BASE_URL}/matches/{match_id}"
    
    return _make_request(url)


def get_match_stats(match_id: str) -> dict | None:
    """
    [Retrieve statistics of a match]
    
    Pobiera szczegółowe statystyki graczy i rund dla konkretnego meczu (match_id).
    """
    url = f"{BASE_URL}/matches/{match_id}/stats"
    
    return _make_request(url)

