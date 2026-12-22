"""
Dane jednego meczu z bazy w kształcie, jakiego potrzebuje build_feature_row, czyli lobby, gracze z profilem
i lifetime sprzed meczu, gry graczy z player_history i gry z /history. Wszystko sprzed startu meczu.
Funkcje dostają połączenie tylko do odczytu z DBManager.connect_read_only i czytają tylko kolumny z list
poniżej. Reszty kolumn kod w ogóle nie dotyka.
"""
import json
import sqlite3
from collections import Counter

from src.features.context_features import CONTEXT_LIMIT, context_before
from src.features.dataset_settings import CONTEXT_DAYS
from src.features.history_features import HISTORY_LIMIT, games_before
from src.features.lifetime_features import MATCH_COLUMNS, lifetime_before_match


LOBBY_COLUMNS = ["match_id", "started_at", "map", "f1_rating", "f2_rating", "f1_win_probability"] # f1_win_probability to szansa od FACEIT, tylko do porównania, model jej nie dostaje.
ROSTER_COLUMNS = ["match_id", "player_id", "team", "skill_level", "membership"]
PROFILE_COLUMNS = ["player_id", "country", "activated_at"]                                        # Z profilu tylko dwa pola. ELO, poziom i liczba meczów w players_cache to stan z ostatniego pobrania.
HISTORY_COLUMNS = ["match_id", "map", "result", "rounds", "final_score", "kd_ratio", "kr_ratio", "adr",
                   "headshots_pct", "mvps", "assists", "triple_kills", "quadro_kills", "penta_kills","finished_at"]
CONTEXT_COLUMNS = ["match_id", "finished_at", "skill_level", "team_avg_level", "opp_avg_level", "team", "won"]


# Dla każdego gracza z meczu jego gry zakończone przed startem tego meczu, maks. 30 najnowszych.
# Podzapytanie idzie po indeksie (player_id, finished_at) od startu meczu wstecz i kończy po 30 grach.
HISTORY_QUERY = f"""
    SELECT r.player_id, m.started_at, {', '.join('h.' + c for c in HISTORY_COLUMNS)}
    FROM match_rosters r
    JOIN collected_matches m ON m.match_id = r.match_id
    JOIN player_history h ON h.rowid IN (
        SELECT rowid FROM player_history
        WHERE player_id = r.player_id AND finished_at < m.started_at AND match_id != r.match_id
        ORDER BY finished_at DESC
        LIMIT {HISTORY_LIMIT}
    )
    WHERE r.match_id = ?
"""

# To samo dla gier z /history, z trzecią granicą: gry nie starsze niż 28 dni, bo tyle zobaczy aplikacja.
# Strona gracza i wynik tamtej gry są w history_rosters (klucz match_id + player_id).
CONTEXT_QUERY = f"""
    SELECT r.player_id, m.started_at, c.match_id, c.finished_at, c.skill_level, c.team_avg_level,
           c.opp_avg_level, hr.team, hr.won
    FROM match_rosters r
    JOIN collected_matches m ON m.match_id = r.match_id
    JOIN history_context c ON c.rowid IN (
        SELECT rowid FROM history_context
        WHERE player_id = r.player_id AND finished_at < m.started_at AND match_id != r.match_id
          AND finished_at >= m.started_at - {CONTEXT_DAYS} * 86400
        ORDER BY finished_at DESC
        LIMIT {CONTEXT_LIMIT}
    )
    LEFT JOIN history_rosters hr ON hr.match_id = c.match_id AND hr.player_id = c.player_id
    WHERE r.match_id = ?
"""


# Migawka lifetime zrobiona po tym meczu i statystyki gracza z tego meczu, które trzeba od niej odjąć.
# Tracker zapisuje migawkę tylko przy snapshot_ok = 1, ale w kodzie i tak jest to sprawdzane drugi raz.
LIFETIME_QUERY = f"""
    SELECT r.player_id, r.snapshot_ok, s.stats_json, {', '.join('p.' + c for c in MATCH_COLUMNS)}
    FROM match_rosters r
    LEFT JOIN lifetime_snapshots s ON s.match_id = r.match_id AND s.player_id = r.player_id
    LEFT JOIN player_match_stats p ON p.match_id = r.match_id AND p.player_id = r.player_id
    WHERE r.match_id = ?
    ORDER BY s.fetched_at
"""


# Odczyt z bazy

def load_lobbies(con: sqlite3.Connection, match_id: str | None = None) -> list[tuple[dict, list[dict]]]:
    """Wczytuje mecze z bazy jako pary (lobby, skład), od najstarszego. Z match_id tylko ten jeden mecz."""
    where, params = ("WHERE match_id = ?", (match_id,)) if match_id else ("", ())
    query = f"SELECT {', '.join(LOBBY_COLUMNS)} FROM collected_matches {where} ORDER BY started_at, match_id"
    lobbies = [dict(zip(LOBBY_COLUMNS, r)) for r in con.execute(query, params)]
    players: dict[str, list[dict]] = {}
    query = f"SELECT {', '.join(ROSTER_COLUMNS)} FROM match_rosters {where}"
    for r in con.execute(query, params):
        player = dict(zip(ROSTER_COLUMNS, r))
        players.setdefault(player.pop("match_id"), []).append(player)
    return [(lobby, players.get(lobby["match_id"], [])) for lobby in lobbies]


def load_profiles(con: sqlite3.Connection, player_ids: list[str] | None = None) -> dict[str, dict]:
    """
    Zwraca słownik: player_id -> kraj i data założenia konta z players_cache (wszyscy gracze albo tylko podani).
    """
    query, params = f"SELECT {', '.join(PROFILE_COLUMNS)} FROM players_cache", ()
    if player_ids:
        query += f" WHERE player_id IN ({', '.join('?' * len(player_ids))})"
        params = tuple(player_ids)
    return {pid: {"country": country, "activated_at": activated_at} for pid, country, activated_at in con.execute(query, params)}


def load_histories(con: sqlite3.Connection, match_id: str) -> dict[str, list[dict]]:
    """Zwraca słownik: player_id -> gry gracza z player_history sprzed startu meczu, od najnowszej."""
    histories: dict[str, list[dict]] = {}
    started_at = None
    for player_id, started_at, *values in con.execute(HISTORY_QUERY, (match_id,)):
        histories.setdefault(player_id, []).append(dict(zip(HISTORY_COLUMNS, values)))
    return {player_id: games_before(games, started_at) for player_id, games in histories.items()}


def load_contexts(con: sqlite3.Connection, match_id: str) -> dict[str, list[dict]]:
    """Zwraca słownik: player_id -> gry gracza z /history (ze stroną i wynikiem) z okna przed meczem."""
    contexts: dict[str, list[dict]] = {}
    started_at = None
    for player_id, started_at, *values in con.execute(CONTEXT_QUERY, (match_id,)):
        contexts.setdefault(player_id, []).append(dict(zip(CONTEXT_COLUMNS, values)))
    return {player_id: context_before(games, started_at, match_id) for player_id, games in contexts.items()}


def load_lifetimes(con: sqlite3.Connection, match_id: str, map_name: str) -> tuple[dict[str, dict | None], Counter]:
    """
    Zwraca słownik: player_id -> lifetime sprzed meczu (migawka po meczu minus ten mecz) albo None, jeśli
    migawki nie da się użyć. Obok licznik: ilu graczy ma lifetime ("ok") i z jakiego powodu reszta go nie ma.
    Wynik meczu jest tu potrzebny tylko do odjęcia meczu od migawki i do sprawdzenia serii, do żadnej cechy nie trafia.
    """
    lifetimes: dict[str, dict | None] = {}
    status: Counter = Counter()
    for player_id, snapshot_ok, stats_json, *values in con.execute(LIFETIME_QUERY, (match_id,)):
        if player_id in lifetimes:
            continue                    # druga migawka po tym samym meczu, liczy się pierwsza
        match = dict(zip(MATCH_COLUMNS, values))
        if snapshot_ok != 1:
            before, reason = None, "snapshot_ok różne od 1"
        elif stats_json is None:
            before, reason = None, "brak migawki"
        elif match["result"] is None:
            before, reason = None, "brak statystyk meczu"
        else:
            before, reason = lifetime_before_match(json.loads(stats_json), match, map_name)
        lifetimes[player_id] = before
        status[reason] += 1
    return lifetimes, status


def match_inputs(con: sqlite3.Connection, lobby: dict, players: list[dict], profiles: dict[str, dict]) -> tuple[dict, Counter]:
    """
    Zbiera wszystko, czego build_feature_row potrzebuje dla jednego meczu, czyli słownik z kluczami lobby,
    players, histories i contexts, a obok licznik z load_lifetimes. profiles to wynik load_profiles.
    """
    no_profile = {"country": None, "activated_at": None}
    lifetimes, status = load_lifetimes(con, lobby["match_id"], lobby["map"])
    players = [dict(p, **profiles.get(p["player_id"], no_profile), lifetime=lifetimes.get(p["player_id"])) for p in players]
    inputs = {"lobby": lobby, "players": players, "histories": load_histories(con, lobby["match_id"]), "contexts": load_contexts(con, lobby["match_id"])}
    return inputs, status
