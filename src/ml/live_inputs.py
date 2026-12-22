"""
Pobiera dane meczu live z FACEIT API w formacie wejściowym dla build_feature_row().
Korzysta z parserów (src.db.parsers) i filtrów czasowych co budowa zbioru treningowego.
"""
import json
import re
import time
from collections import Counter
from dataclasses import asdict

from src.collect import faceit_api_client as api
from src.db.parsers import (compact_lifetime, parse_history_context, parse_history_rosters,parse_player_history, parse_player_profile, parse_roster)
from src.features.context_features import CONTEXT_LIMIT, context_before
from src.features.dataset_settings import CONTEXT_DAYS, MAIN_QUEUES
from src.features.history_features import HISTORY_LIMIT, games_before
from src.features.lifetime_features import lifetime_numbers

# id meczu, np. 1-01234567-89ab-cdef-0123-456789abcdef (w linku do pokoju stoi po /room/)
MATCH_ID_PATTERN = re.compile(r"\d+-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
CLOSED_STATUSES = {"FINISHED", "CANCELLED", "ABORTED"}   # po takim statusie nie ma już czego przewidywać
TEAM_SIZE = 5


def extract_match_id(text: str) -> str:
    """
    Zwraca id meczu z wklejonego linku do pokoju (także z końcówką, np. /scoreboard) albo z samego id.
    Gdy w tekście nie ma id meczu, rzuca ValueError.
    """
    found = MATCH_ID_PATTERN.search(text)
    if not found:
        raise ValueError(f"Nie ma id meczu w tekście: {text!r}. Wklej link do pokoju FACEIT albo samo id.")
    return found.group()


def check_match(details: dict) -> None:
    """
    Przepuszcza tylko mecze takie jak w zbiorze: CS2, BO1 z matchmakingu, 5 na 5 i jeszcze bez wyniku.
    Na innych model się nie uczył, więc jego szansa nic by dla nich nie znaczyła. Rzuca ValueError z powodem.
    """
    match_id, status = details.get("match_id"), details.get("status")
    if status in CLOSED_STATUSES:
        raise ValueError(f"Mecz {match_id} jest już zakończony lub przerwany (status: {status})")
    if details.get("game") != "cs2":
        raise ValueError(f"Mecz {match_id} nie jest z CS2 (gra: {details.get('game')})")
    # ten sam warunek co w track.py; samo best_of nie wystarcza, bo mecz ligowy (np. ESEA) też może być BO1
    best_of, competition = details.get("best_of"), details.get("competition_type")
    if best_of != 1 or competition != "matchmaking":
        raise ValueError(f"Mecz {match_id} nie jest BO1 z matchmakingu (best_of: {best_of}, rozgrywki: {competition})")
    queue = details.get("competition_name")
    if queue not in MAIN_QUEUES:
        raise ValueError(f"Mecz {match_id} jest z kolejki {queue}, a model zna tylko: {', '.join(MAIN_QUEUES)}")
    sizes = Counter(player.team for player in parse_roster(details))
    if sizes["faction1"] != TEAM_SIZE or sizes["faction2"] != TEAM_SIZE:
        raise ValueError(f"Mecz {match_id} nie ma składu 5 na 5 ({sizes['faction1']} na {sizes['faction2']})")


def lobby_from_details(details: dict) -> tuple[dict, list[dict], str | None]:
    """Wyciąga z odpowiedzi details rating drużyn, skład i wybraną mapę (None w fazie banów)"""
    teams = details["teams"]
    # "or {}" także na wypadek null w odpowiedzi. Brak ratingu to wtedy None, tak samo jak NULL z bazy
    lobby = {"f1_rating": (teams["faction1"].get("stats") or {}).get("rating"),
             "f2_rating": (teams["faction2"].get("stats") or {}).get("rating"),
             "f1_name": teams["faction1"].get("name"), "f2_name": teams["faction2"].get("name")}
    players = [{"player_id": r.player_id, "team": r.team, "skill_level": r.skill_level,
                "membership": r.membership} for r in parse_roster(details)]
    voting = details.get("voting") or {}
    picked = ((voting.get("map") or {}).get("pick") or [None])[0]
    return lobby, players, picked


def profile_fields(profile: dict | None) -> dict:
    """Z profilu pobiera tylko kraj i data założenia konta"""
    if not profile:
        return {"country": None, "activated_at": None}
    parsed = parse_player_profile(profile)
    return {"country": parsed.country, "activated_at": parsed.activated_at}


def history_from_stats(player_id: str, stats: dict | None, before: int) -> list[dict]:
    """Gry z /stats (pola takie same jak w player_history), tylko te zakończone przed chwilą before."""
    games = [asdict(g) for g in parse_player_history(player_id, stats or {})]
    return games_before(games, before)


def context_from_history(player_id: str, history: dict | None, before: int, match_id: str) -> list[dict]:
    """Gry z /history z poziomami, stroną i wynikiem gracza """
    history = history or {}
    own = {r.match_id: r for r in parse_history_rosters(history) if r.player_id == player_id}
    games = []
    for entry in parse_history_context(player_id, history):
        game = asdict(entry)
        roster = own.get(entry.match_id)
        game["team"] = roster.team if roster else None
        game["won"] = roster.won if roster else None
        games.append(game)
    return context_before(games, before, match_id)


def lifetime_from_api(response: dict | None) -> dict | None:
    """Lifetime z API przez ten sam compact_lifetime co migawki trackera."""
    compact = compact_lifetime(response)
    return lifetime_numbers(json.loads(compact)) if compact else None

def collect_live_inputs(match_id: str) -> tuple[dict, str | None]:
    """
    Pobiera z API pełne dane aktywnego meczu potrzebne dla build_feature_row(). Obok zwraca wybraną mapę
    (None w fazie banów). ValueError, gdy API nie zna meczu, check_match go nie przepuszcza albo brakuje
    statystyk któregoś gracza.
    """
    details = api.get_match_details(match_id)
    if not details:
        raise ValueError(f"API nie zwróciło meczu {match_id}")

    check_match(details)

    lobby, players, picked_map = lobby_from_details(details)
    before = details.get("started_at") or int(time.time())
    lobby["missing"] = 0
    lobby["started_at"] = before
    context_from = before - CONTEXT_DAYS * 86400

    histories = {}
    contexts = {}

    for player in players:
        pid = player["player_id"]

        raw_stats = api.get_player_match_stats(pid, limit=HISTORY_LIMIT, to_timestamp=before * 1000)
        # None to błąd API, a nowy gracz ma pustą listę gier. W zbiorze takich braków nie ma, bo mecz dostaje
        # wtedy status FAILED i historia jest pobierana jeszcze raz (enrich_history.py). Tutaj gracz udawałby
        # nowego i szansa jego drużyny spadłaby średnio o ok. 9 p.p. (400 meczów z treningu), więc lepiej przerwać.
        if raw_stats is None:
            raise ValueError(f"API nie oddało statystyk gracza {pid}. Spróbuj jeszcze raz.")
        raw_history = api.get_player_history(
            pid, limit=CONTEXT_LIMIT, from_timestamp=context_from, to_timestamp=before
        )
        raw_profile = api.get_player_by_player_id(pid)
        raw_lifetime = api.get_player_lifetime_stats(pid)

        histories[pid] = history_from_stats(pid, raw_stats, before)
        if histories[pid] and None in (raw_history, raw_profile, raw_lifetime):
              lobby["missing"] += 1
        contexts[pid] = context_from_history(pid, raw_history, before, match_id)
        player.update(profile_fields(raw_profile))
        player["lifetime"] = lifetime_from_api(raw_lifetime)

    inputs = {
        "lobby": lobby,
        "players": players,
        "histories": histories,
        "contexts": contexts,
    }
    return inputs, picked_map