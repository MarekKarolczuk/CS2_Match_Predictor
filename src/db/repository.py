
# Warstwa dostępu do danych.Izoluje zapytania SQL od logiki procesów track.py, enrich_history.py i seeds.py.
# Przyjmuje sparsowane obiekty dataclass z modułu parsers.py i zapisuje je w bazie SQLite.


import time
from dataclasses import astuple, fields
from typing import Any, Dict, Iterable, List, Optional

from src.db.db_manager import DBManager
from src.db.parsers import (
    CollectedMatch,
    HistoryContext,
    HistoryRoster,
    PlayerCache,
    PlayerHistoryEntry,
    PlayerMatchStats,
    compact_lifetime,
    lifetime_matches,
    parse_player_match_stats,
    parse_roster,
)

def _now() -> int:
    return int(time.time())

def _save_match_children(cur, details: Dict[str, Any], match_stats: Dict[str, Any]) -> None:
    roster_list = parse_roster(details)

    # w meczu grają też obcy gracze spoza puli trzeba wyrzucic ich id + nick do players_cache,
    # żeby nie wywaliło błędu klucza obcego (FK) przy zapisie do match_rosters i player_match_stats
    cur.executemany(
        "INSERT OR IGNORE INTO players_cache (player_id, nickname) VALUES (?, ?)",
        [(r.player_id, r.nickname) for r in roster_list],
    )

    # match_rosters jawna lista kolumn (elo_before i pola migawki wypełnia track.py)
    cur.executemany(
        """
        INSERT OR IGNORE INTO match_rosters (match_id, player_id, team, membership, skill_level, is_leader)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [(r.match_id, r.player_id, r.team, r.membership, r.skill_level, r.is_leader) for r in roster_list],
    )

    # player_match_stats mapowanie pól dataclass na schemat tabeli
    player_stats_list = parse_player_match_stats(match_stats, details=details)
    if player_stats_list:
        stat_cols = [f.name for f in fields(PlayerMatchStats)] # nazwy kolumn i wartości brane automatycznie z pól dataclass (pola w parsers.py muszą być 1:1 ze schema.sql)
        placeholders = ", ".join("?" * len(stat_cols))
        cur.executemany(
            f"INSERT OR IGNORE INTO player_match_stats ({', '.join(stat_cols)}) VALUES ({placeholders})",
            [astuple(p) for p in player_stats_list],
        )

def save_collected_match(parsed_match: CollectedMatch, details: Dict[str, Any], match_stats: Dict[str, Any], db: DBManager) -> None:
    """zapisuje mecz, składy i statystyki w 1 transakcji, jak coś padnie po drodze, cofa całość (brak niekompletnych meczów w bazie)."""
    columns = [f.name for f in fields(CollectedMatch)]
    placeholders = ", ".join("?" * len(columns))
    with db.transaction() as cur:
        cur.execute(
            f"INSERT OR IGNORE INTO collected_matches ({', '.join(columns)}) VALUES ({placeholders})",
            astuple(parsed_match),
        )
        _save_match_children(cur, details, match_stats)

def save_player_profile(profile: PlayerCache, friends_ids: List[str], db: DBManager, fetched_at: Optional[int] = None) -> None:
    """
    Aktualizuje profil gracza w players_cache oraz zapisuje znajomych (z czasem pobrania).
    Zamiast INSERT OR REPLACE zastosowano kombinację INSERT OR IGNORE + UPDATE.
    W SQLite instrukcja REPLACE usuwa stary wiersz (DELETE) przed wstawieniem nowego, co przez klauzulę
    ON DELETE CASCADE skasowałoby powiązane rekordy gracza w tracked_players i match_rosters.
    Dodatkowo UPDATE zachowuje oryginalną wartość kolumny first_seen.
    """
    fetched_at = fetched_at or _now()
    with db.transaction() as cur:
        # Utworzenie wiersza, jeśli gracz nie istnieje jeszcze w bazie (ustawia domyślne first_seen)
        cur.execute(
            "INSERT OR IGNORE INTO players_cache (player_id, nickname) VALUES (?, ?)",
            (profile.player_id, profile.nickname),
        )
        # Zapis listy znajomych ze znacznikiem czasu pobrania (stan na moment odpytania API)
        cur.executemany(
            "INSERT OR IGNORE INTO player_friends (player_id, friend_id, fetched_at) VALUES (?, ?, ?)",
            [(profile.player_id, f_id, fetched_at) for f_id in friends_ids],
        )
        # Nadpisanie mutowalnych danych profilu (Strefa 1) bez naruszania kluczy obcych i first_seen
        cur.execute(
            """
            UPDATE players_cache
            SET nickname = ?,
                country = ?,
                activated_at = ?,
                skill_level = ?,
                elo = ?,
                stats_json = ?,
                cs2_matches_count = ?,
                all_matches_count = ?,
                cached_at = ?,
                raw_json = ?
            WHERE player_id = ?
            """,
            (
                profile.nickname,
                profile.country,
                profile.activated_at,
                profile.skill_level,
                profile.elo,
                profile.stats_json,
                profile.cs2_matches_count,
                profile.all_matches_count,
                fetched_at,
                profile.raw_json,
                profile.player_id,
            ),
        )

def save_lifetime_snapshot(player_id: str, lifetime_stats: Optional[Dict[str, Any]], db: DBManager, fetched_at: Optional[int] = None,match_id: Optional[str] = None,) -> bool:
    """
    dopisuje migawkę statystyk lifetime nie nadpisując starych.
    match_id = mecz, po którym zrobiono migawkę (tylko track.py).
    """
    compact = compact_lifetime(lifetime_stats)
    if compact is None:
        return False
    
    # match_id or "" zamiast None, bo match_id jest częścią PRIMARY KEY (w SQLite NULL w kluczu głównym psuje INSERT OR IGNORE)
    db.execute_write(
        "INSERT OR IGNORE INTO lifetime_snapshots (player_id, fetched_at, matches, stats_json, match_id) VALUES (?, ?, ?, ?, ?)",
        (player_id, fetched_at or _now(), lifetime_matches(lifetime_stats), compact, match_id or ""),
    )
    return True

def save_player_history(entries: List[PlayerHistoryEntry], db: DBManager) -> None:
    """Zapisuje listę sparsowanych meczów historycznych do player_history."""
    rows = [astuple(e) for e in entries]
    if not rows:
        return

    col_names = ", ".join(f.name for f in fields(PlayerHistoryEntry)) # nazwy kolumn i wartości brane automatycznie z pól dataclass (pola w parsers.py muszą być 1:1 ze schema.sql)
    placeholders = ", ".join("?" for _ in fields(PlayerHistoryEntry))
    db.execute_write_many(
        f"INSERT OR IGNORE INTO player_history ({col_names}) VALUES ({placeholders})",
        rows,
    )

def save_history_context(entries: Iterable[HistoryContext], db: DBManager) -> None:
    """zapisuje poziomy z chwili meczów z historii, do tabeli history_context."""
    rows = [astuple(e) for e in entries]
    if not rows:
        return
    col_names = ", ".join(f.name for f in fields(HistoryContext)) # nazwy kolumn i wartości brane automatycznie z pól dataclass (pola w parsers.py muszą być 1:1 ze schema.sql)
    placeholders = ", ".join("?" for _ in fields(HistoryContext))
    db.execute_write_many(f"INSERT OR IGNORE INTO history_context ({col_names}) VALUES ({placeholders})", rows)

def save_history_rosters(entries: Iterable[HistoryRoster], db: DBManager) -> None:
    """pełne składy meczów z historii. Mecz zapisany wcześniej (z historii innego gracza) jest pomijany."""
    rows = [astuple(e) for e in entries]
    if not rows:
        return
    col_names = ", ".join(f.name for f in fields(HistoryRoster)) # nazwy kolumn i wartości brane automatycznie z pól dataclass (pola w parsers.py muszą być 1:1 ze schema.sql)
    placeholders = ", ".join("?" for _ in fields(HistoryRoster))
    db.execute_write_many(f"INSERT OR IGNORE INTO history_rosters ({col_names}) VALUES ({placeholders})", rows)

def save_roster_snapshots(rows: List[Dict[str, Any]], db: DBManager) -> None:
    """ELO po meczu, wyliczone ELO przed meczem i ważność migawki dla każdego gracza."""
    if not rows:
        return
    db.execute_write_many(
        """
        UPDATE match_rosters
        SET elo_after = ?, elo_before = ?, elo_before_exact = ?, snapshot_at = ?, snapshot_ok = ?
        WHERE match_id = ? AND player_id = ?
        """,
        [
            (r["elo_after"], r["elo_before"], r["elo_before_exact"], r["snapshot_at"], r["snapshot_ok"],
             r["match_id"], r["player_id"])
            for r in rows
        ],
    )
