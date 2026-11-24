"""
track.py główny skrypt zbierający mecze FACEIT na żywo (od pustej bazy).

JAK TEN PLIK ŁĄCZY SIĘ Z RESZTĄ PROJEKTU:
  - seeds.py             -> lista 86 graczy startowych (ALL_SEEDS) do rozruchu pustej bazy.
  - faceit_api_client.py -> zapytania HTTP GET do FACEIT Data API v4.
  - parsers.py           -> zamiana surowych słowników JSON z API na obiekty dataclass.
  - repository.py        -> gotowe funkcje zapisujące obiekty dataclass do tabel SQLite.
  - enrich_history.py    -> dociąganie w tle statystyk z 30 poprzednich meczów (tabela player_history).
  - schema.sql           -> definicja bazy podzielonej na:
       * STREFĘ 1 (Cache Live):      players_cache, tracked_players, player_friends
       * STREFĘ 2 (Point-in-Time):   collected_matches, match_rosters, player_match_stats,
                                     lifetime_snapshots, history_context, history_rosters, player_history

DLACZEGO SKRYPT DZIAŁA W PĘTLI NA ŻYWO (ZASADA ANTY-LEAKAGE):
  API FACEIT nie zwraca historycznego ELO ani statystyk lifetime sprzed meczu podaje tylko stan bieżący.
  Dlatego skrypt śledzi pulę aktywnych graczy (po --per-level na każdy poziom 1-10):
  1. Wykrywa świeżo zakończony mecz matchmakingu 5v5 i wrzuca go do tabeli `tracker_queue`.
  2. Czeka `--min-delay-minutes` (domyślnie 5 min), aż serwery FACEIT przeliczą ELO i statystyki.
  3. Mecz starszy niż MAX_MATCH_AGE_MINUTES (30 min) jest pomijany, bo jego migawka byłaby już nieważna.
  4. Pobiera szczegóły meczu, statystyki z meczu oraz robi "migawkę" (profil + lifetime) wszystkim 10 graczom.
  5. Sprawdza w `/history` każdego z 10 graczy, czy ten mecz nadal jest jego ostatnim zakończonym meczem.
     Jeśli tak -> migawka jest czysta (`snapshot_ok = 1`). Jeśli zdążył zagrać kolejny mecz -> `snapshot_ok = 0`.
  6. Odtwarza ELO sprzed meczu (`elo_before`) dla obu drużyn:
       delta_drużyny = średnie_ELO_po_meczu_5_graczy - rating_drużyny_z_pokoju_meczowego
       elo_before    = elo_after - delta_drużyny
  7. Dla graczy ze śledzonej puli bierze też ich dokładne ELO sprzed meczu (`elo_before_exact`) zapisane
     w `tracked_players.last_elo` przy poprzedniej migawce pozwala to mierzyć średni błąd wzoru (MAE).

----------------------------------------------------- URUCHOMIENIE -----------------------------------------------------
URUCHOMIENIE (z głównego katalogu projektu):
  python -m src.collect.track --per-level 150 --poll-minutes 15 --enrich-per-cycle 0
  python -m src.collect.track --status    # raport o stanie bazy i koniec (działa też w drugim oknie, obok trackera)
  python -m src.collect.track --help      # wszystkie opcje i ich wartości domyślne         # wypisuje raport o stanie bazy i kończy
"""

import argparse
import logging
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from src.collect.seeds import ALL_SEEDS
from src.collect.faceit_api_client import (
    get_match_details,
    get_match_stats,
    get_player_by_nickname,
    get_player_by_player_id,
    get_player_history,
    get_player_lifetime_stats,
)
from src.db.db_manager import DBManager
from src.db.repository import (
    save_collected_match,
    save_history_context,
    save_history_rosters,
    save_lifetime_snapshot,
    save_player_profile,
    save_roster_snapshots,
)
from src.db.parsers import (
    MatchRoster,
    _elo,
    _level,
    _safe_int,
    lifetime_matches,
    parse_friends,
    parse_history_context,
    parse_history_rosters,
    parse_match_details,
    parse_player_profile,
    parse_roster,
)
from src.collect.enrich_history import enrich_single_match, get_pending_matches

logger = logging.getLogger("Tracker")

# --- STAŁE KONFIGURACYJNE ---
HISTORY_CHECK_LIMIT = 31      # badany mecz + 30 wcześniejszych meczów (do history_context i history_rosters)
DETECT_LIMIT = 5              # ile ostatnich meczów pobierać przy zwykłym sprawdzaniu gracza co kilka minut
MAX_ATTEMPTS = 6              # po ilu nieudanych próbach oznaczyć mecz w tracker_queue jako FAILED
MAX_ELO_CHANGE = 70           # bezpiecznik: zmiana ELO drużyny > 70 pkt oznacza błąd API -> elo_before = NULL
ACTIVE_DAYS_ON_ADD = 7        # do puli trafiają tylko gracze z meczem 5v5 matchmaking w ostatnich 7 dniach
RECHECK_INACTIVE_DAYS = 7     # po ilu dniach wyłączony gracz (active = 0) może wrócić do puli kandydatów
QUEUE_BATCH_IN_POLL = 2       # ile meczów z kolejki przetworzyć między sprawdzeniami kolejnych graczy
QUEUE_BATCH_IN_CYCLE = 25     # ile meczów z kolejki obsłużyć na koniec cyklu (25 x 32 zapytania = 800, ok. 3 min bez sprawdzania graczy)
MAX_MATCH_AGE_MINUTES = 30    # starszy mecz jest pomijany: migawka po 30min po meczu daje ELO sprzed meczu w mniejszej ilosci przypadków (bo gracze którzy zagrają kolejny mecz psują migawkę)

# Pamięć podręczna jednego uruchomienia (resetowana na starcie run_tracker)
_skip_this_run: set[str] = set()      # player_id pominięte w tym uruchomieniu (np. pełny poziom lub brak odpowiedzi API)
_seeds_todo: list[str] | None = None  # lista nicków z seeds.py pozostałych do sprawdzenia


# ============================================================================
# CZAS (osobne funkcje, aby testy jednostkowe mogły podmienić zegar)
# ============================================================================

def now() -> int:
    """Zwraca bieżący czas jako Unix timestamp (w sekundach)."""
    return int(time.time())


def pause(seconds: float) -> None:
    """Odczekuje podaną liczbę sekund między zapytaniami do FACEIT API."""
    if seconds > 0:
        time.sleep(seconds)


# ============================================================================
# FUNKCJE POMOCNICZE (odczyt prostych pól z odpowiedzi API i bazy)
# ============================================================================

def finished_items(history_response: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Zwraca listę wszystkich zakończonych meczów gracza z odpowiedzi get_player_history(), posortowaną od najnowszego."""
    if not history_response:
        return []
    items = [
        it for it in history_response.get("items", [])
        if str(it.get("status", "")).lower() == "finished"
    ]
    for it in items:
        it["finished_at"] = _safe_int(it.get("finished_at"), 0)
    return sorted(items, key=lambda it: it["finished_at"], reverse=True)


def is_matchmaking(item: dict[str, Any]) -> bool:
    """Zwraca True tylko dla zwykłego matchmakingu 5v5 (pomija huby, turnieje i 2v2) za pomocą get_player_history()"""
    return item.get("game_mode") == "5v5" and item.get("competition_type") == "matchmaking"


def profile_elo(profile: dict[str, Any] | None) -> int | None:
    """Wyciąga aktualne ELO gracza w CS2 ze słownika profilu z get_player_by_nickname() lub get_player_by_player_id() (ELO 0 w kalibracji zwraca None przez _elo)."""
    if not profile:
        return None
    cs2 = ((profile.get("games") or {}).get("cs2")) or {}
    return _elo(cs2.get("faceit_elo"))


def profile_level(profile: dict[str, Any] | None) -> int | None:
    """Wyciąga aktualny poziom 1-10 gracza w CS2 (poziom 0 z get_player_by_nickname() lub get_player_by_player_id() zwraca None przez _level)."""
    if not profile:
        return None
    cs2 = ((profile.get("games") or {}).get("cs2")) or {}
    return _level(cs2.get("skill_level"))


def tracked_rows(db: DBManager,where: str = "active = 1",params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """
    Pobiera wiersze z tabeli tracked_players (Strefa 1) jako listę słowników (klucz = nazwa kolumny).
    1 wiersz = 1 śledzony gracz, niezależnie od tego, czy jest aktywny (active = 1) czy nie (active = 0).

    db:     instancja DBManager obsługująca połączenie z bazą SQLite.
    where:  warunek SQL po klauzuli WHERE (domyślnie 'active = 1', czyli tylko aktywni gracze).
    params: krotka parametrów podstawianych za znaki '?' w warunku where.
    """
    cols = [
        "player_id", "nickname", "last_seen_match", "added_at", "level_band",
        "last_elo", "last_elo_at", "last_matches", "last_seen_finished_at",
        "last_polled_at", "active",
    ]
    rows = db.fetch_all(f"SELECT {', '.join(cols)} FROM tracked_players WHERE {where}", params)
    return [dict(zip(cols, r)) for r in rows]


# ============================================================================
# ZARZĄDZANIE PULĄ ŚLEDZONYCH GRACZY (tracked_players)
# ============================================================================

def active_per_level(db: DBManager) -> dict[int, int]:
    """Zwraca słownik ile jest aktywnych graczy (active = 1) na każdym poziomie 1-10 w tabeli tracked_players. np. 1 (lvl) : 40 (graczy), 2 (lvl) : 38 (graczy), ... """
    counts: dict[int, int] = dict.fromkeys(range(1, 11), 0) # to samo co {lvl: 0 for lvl in range(1, 11)}
    rows = db.fetch_all("SELECT level_band, COUNT(*) FROM tracked_players WHERE active = 1 GROUP BY level_band")
    for lvl, n in rows:
        if lvl in counts:
            counts[lvl] = n
    return counts


def seed_candidates(db: DBManager, delay: float) -> Iterator[dict[str, Any]]:
    """
    Pierwsze źródło kandydatów: gracze z listy ALL_SEEDS w pliku seeds.py.
    Zamienia nick na player_id przez API i pomija graczy już aktywnych lub odrzuconych w ostatnich 7 dniach.
    """
    global _seeds_todo
    cutoff = now() - RECHECK_INACTIVE_DAYS * 86400

    if _seeds_todo is None:
        rows = db.fetch_all(
            "SELECT nickname FROM tracked_players WHERE active = 1 OR (deactivated_at IS NOT NULL AND deactivated_at >= ?)",
            (cutoff,),
        )
        known = {str(n).lower() for (n,) in rows}
        _seeds_todo = [n for n in dict.fromkeys(ALL_SEEDS) if n.lower() not in known]

    while _seeds_todo:
        nick = _seeds_todo.pop(0)
        profile = get_player_by_nickname(nick)
        pause(delay)

        player_id = (profile or {}).get("player_id")
        if not player_id:
            logger.warning(f"Seed {nick}: API nie zwraca gracza o takim nicku, pomijam.")
            continue

        already_tracked = db.fetch_one(
            "SELECT 1 FROM tracked_players WHERE player_id = ? AND (active = 1 OR (deactivated_at IS NOT NULL AND deactivated_at >= ?))",
            (player_id, cutoff),
        )
        if already_tracked:
            continue

        yield {"player_id": player_id, "nickname": profile.get("nickname") or nick, "level": None}


def candidates(db: DBManager, limit: int = 3000) -> Iterator[dict[str, Any]]:
    """
    Drugie źródło kandydatów: gracze napotkani w zebranych meczach z ostatnich 3 dni.
    Pomija kolegów z drużyny (party) śledzonych graczy, więc dobiera głównie ich przeciwników.
    dzięki temu pula sama rośnie od kilku seedów do pełnych 10 * per_level graczy.
    """
    newest = db.fetch_one("SELECT MAX(finished_at) FROM collected_matches")[0]
    if newest is None:
        return

    inactive_cutoff = now() - RECHECK_INACTIVE_DAYS * 86400
    rows = db.fetch_all(
        """
        SELECT mr.player_id, pc.nickname, mr.skill_level, pc.skill_level, pc.cached_at, cm.finished_at
        FROM match_rosters AS mr
        JOIN collected_matches AS cm ON cm.match_id = mr.match_id
        JOIN players_cache AS pc ON pc.player_id = mr.player_id
        LEFT JOIN tracked_players AS tp ON tp.player_id = mr.player_id
        WHERE (tp.player_id IS NULL OR (tp.active = 0 AND (tp.deactivated_at IS NULL OR tp.deactivated_at < ?)))
          AND cm.finished_at >= ?
          AND NOT EXISTS (
              SELECT 1 FROM match_rosters AS mr2
              JOIN tracked_players AS tp2 ON tp2.player_id = mr2.player_id AND tp2.active = 1
              WHERE mr2.match_id = mr.match_id AND mr2.team = mr.team AND mr2.player_id != mr.player_id
          )
        ORDER BY cm.finished_at DESC
        LIMIT ?
        """,
        (inactive_cutoff, newest - 3 * 86400, limit),
    )

    seen: set[str] = set()
    for pid, nick, roster_lvl, cache_lvl, cached_at, fin in rows:
        if pid in seen:
            continue
        seen.add(pid)
        lvl = cache_lvl if (cache_lvl and cached_at and cached_at >= fin) else roster_lvl  # profil pobrany po tym meczu ma świeższy poziom niż match_rosters
        if lvl:
            yield {"player_id": pid, "nickname": nick, "level": lvl}


def add_tracked_player(db: DBManager, player_id: str, nickname: str, delay: float, allowed_levels: set[int] | None = None) -> int | None:
    """
    Sprawdza kandydata i dodaje go do tabeli tracked_players
    Brak matchmakingu 5v5 w ostatnich 7 dniach -> zapisuje jako active = 0 (karencja 7 dni)
    Pobiera profil i sprawdza, czy poziom gracza jest potrzebny (allowed_levels).
    Pobiera statystyki lifetime, zapisuje migawkę startową i aktywuje gracza w puli.
    Zwraca:
        int (1-10): poziom dodanego gracza (potrzebny w replenish() do odjęcia 1 z braków na tym poziomie).
        None:       kandydat został odrzucony lub wystąpił błąd API.
    """
    history = get_player_history(player_id, limit=DETECT_LIMIT)
    pause(delay)
    if history is None:
        return None

    items = finished_items(history)
    matchmaking_5v5 = [item for item in items if is_matchmaking(item)]  # zwraca mecze tylko i wyłącznie 5v5 matchmaking zgodnie z definicją w is_matchmaking()
    active_cutoff = now() - ACTIVE_DAYS_ON_ADD * 86400

    # Kandydat nieaktywny zapisywany na 7-dniową karencję (active = 0)
    if not matchmaking_5v5 or matchmaking_5v5[0]["finished_at"] < active_cutoff:
        current_time = now()
        with db.transaction() as cur:
            # Wpis w players_cache jest wymagany przez klucz obcy (FK) w tracked_players
            cur.execute(
                "INSERT OR IGNORE INTO players_cache (player_id, nickname) VALUES (?, ?)",
                (player_id, nickname),
            )
            cur.execute(
                """
                INSERT INTO tracked_players (player_id, nickname, added_at, active, deactivated_at)
                VALUES (?, ?, ?, 0, ?)
                ON CONFLICT(player_id) DO UPDATE SET
                    active = 0,
                    deactivated_at = excluded.deactivated_at
                """,
                (player_id, nickname, current_time, current_time),
            )
        return None

    # Profil i poziom przed lifetime: gracz z poziomu, który ma już komplet, nie kosztuje trzeciego zapytania do API
    # fetched_at przed zapytaniem, tak samo jak snapshot_at w _collect_player_snapshots. Mecz zakończony w trakcie
    # zapytania wypadnie wtedy po last_elo_at i exact_before odrzuci last_elo (nie wiadomo, czy ten mecz już w nim jest)
    fetched_at = now()
    profile = get_player_by_player_id(player_id)
    pause(delay)

    level = profile_level(profile)
    if not profile or level is None:
        return None
    if allowed_levels is not None and level not in allowed_levels:
        return None

    # Pobranie statystyk lifetime i zapis migawki startowej
    lifetime = get_player_lifetime_stats(player_id)
    pause(delay)

    # parse_player_profile() potrzebuje lifetime do zliczenia meczów. Wyzerowany stats_json=None,
    # nie dubluje ciężkiego JSON-a w players_cache (odchudzony trafia niżej do lifetime_snapshots)
    parsed_profile = replace(parse_player_profile(profile, lifetime_stats=lifetime), stats_json=None)
    save_player_profile(parsed_profile, parse_friends(profile), db, fetched_at=fetched_at)  #  players_cache + player_friends
    save_lifetime_snapshot(player_id, lifetime, db, fetched_at=fetched_at)                  #  lifetime_snapshots


    # Rejestracja aktywnego gracza w puli śledzenia
    last_match = items[0]
    db.execute_write(
        """
        INSERT OR REPLACE INTO tracked_players (
            player_id, nickname, last_seen_match, added_at, level_band,
            last_elo, last_elo_at, last_matches, last_seen_finished_at,
            last_polled_at, active, deactivated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, NULL)
        """,
        (
            player_id,
            profile.get("nickname") or nickname,
            last_match["match_id"],
            fetched_at,
            level,
            profile_elo(profile),
            fetched_at,
            lifetime_matches(lifetime),
            last_match["finished_at"],
            fetched_at,
        ),
    )
    return level

def _trim_excess_players(db: DBManager, counts: dict[int, int], per_level: int, delay: float, inactive_hours: int) -> None:
    """
    Wyłącza nadmiarowych graczy na poziomach przekraczających limit `per_level`
    (np. po awansach lub spadkach graczy pomiędzy poziomami).
    Wybiera graczy z najstarszym wpisem `last_elo_at`, wykonuje ostatnie sprawdzenie
    meczów (`poll_player`) oraz ustawia `active = 0` wraz z czasem wyłączenia (`deactivated_at`).
    """
    for lvl, count in counts.items():
        if count <= per_level:
            continue

        # Pobiera tylko tylu graczy, o ilu przekroczono limit na danym poziomie
        excess = tracked_rows(
            db,
            "active = 1 AND level_band = ? ORDER BY last_elo_at LIMIT ?",
            (lvl, count - per_level),
        )
        for player in excess:
            # Ostatni odczyt przed wyłączeniem, aby nie zgubić ostatnich meczów
            poll_player(db, player, inactive_hours)
            pause(delay)
            db.execute_write(
                "UPDATE tracked_players SET active = 0, deactivated_at = ? WHERE player_id = ?",
                (now(), player["player_id"]),
            )


def _fill_missing_levels(db: DBManager, missing: dict[int, int], max_new: int, delay: float, skip_ids: set[str]) -> int:
    """
    Dobiera nowych graczy na poziomy, na których jest ich mniej niż per_level.
    Najpierw sprawdza seedy z seeds.py, potem graczy z zebranych meczów.
    Kończy po dodaniu max_new graczy albo po uzupełnieniu wszystkich braków. Zwraca liczbę dodanych graczy.
    """
    added = 0
    for source in (seed_candidates(db, delay), candidates(db)):
        for cand in source:
            if cand["player_id"] in skip_ids:
                continue
            # Pomija kandydata, jeśli jego znany poziom ma już komplet graczy
            if cand["level"] is not None and cand["level"] not in missing:
                continue

            level = add_tracked_player(
                db,
                cand["player_id"],
                cand["nickname"],
                delay,
                allowed_levels=set(missing),
            )
            if level is None:
                # Zapisuje odrzucone ID, aby nie sprawdzać go ponownie w tym samym przebiegu
                skip_ids.add(cand["player_id"])
                continue

            added += 1
            missing[level] -= 1
            # Usuwa poziom ze słownika braków po osiągnięciu pełnego limitu
            if missing[level] <= 0:
                del missing[level]
            # Warunek końca zaraz po dodaniu gracza, a nie na początku pętli: `for` pobiera kolejnego kandydata, zanim
            # wejdzie do środka, a przy seedzie to już zdjęcie nicka z listy i zapytanie do API (nick przepadałby)
            if added >= max_new or not missing:
                return added

    return added


def replenish(db: DBManager, per_level: int, max_new: int, delay: float, inactive_hours: int = 72) -> int:
    """
    Pilnuje, żeby na każdym z 10 poziomów było per_level aktywnych graczy.
    Nadmiar: wyłącza graczy z najstarszą migawką (last_elo_at).
    Niedobór: dodaje najwyżej max_new nowych graczy na cykl, z seedów albo z zebranych meczów.

    Zwraca liczbę graczy dodanych w tym cyklu.
    """
    counts = active_per_level(db)
    _trim_excess_players(db, counts, per_level, delay, inactive_hours)

    # Wyznaczenie brakującej liczby graczy na poszczególnych poziomach
    missing = {lvl: per_level - count for lvl, count in counts.items() if count < per_level}
    if not missing or max_new <= 0:
        return 0

    # Dobór nowych graczy i zalogowanie aktualnego stanu puli po zmianie
    added = _fill_missing_levels(db, missing, max_new, delay, _skip_this_run)
    if added:
        current_counts = list(active_per_level(db).values())
        logger.info(f"Dodano do śledzenia {added} graczy. Aktywni na poziomach 1-10: {current_counts}")
    return added

# ============================================================================
# SPRAWDZANIE HISTORII GRACZY (kolejkowanie nowych meczów w tracker_queue)
# ============================================================================

def poll_player(db: DBManager, player: dict[str, Any], inactive_hours: int) -> int:
    """
    Sprawdza ostatnie mecze pojedynczego śledzonego gracza:
    - Dopisuje nowe mecze matchmakingu 5v5 (zakończone po last_seen_finished_at) do tracker_queue. 
    Mecz za stary na migawkę process_queue od razu oznaczy jako SKIPPED, więc w kolejce widać, ile meczów przepada.
    - Wyłącza gracza z puli (active = 0), jeśli nie rozegrał meczu 5v5 przez inactive_hours.

    Zwraca liczbę nowych meczów dodanych do kolejki.
    """
    polled_at = now()
    last_seen = player["last_seen_finished_at"] or 0

    # 5 ostatnich gier (DETECT_LIMIT) wystarcza. Między sprawdzeniami (co kilkanaście minut) gracz kończy najwyżej jeden mecz,
    # a starsze mecze po dłuższej przerwie i tak byłyby za stare na migawkę (MAX_MATCH_AGE_MINUTES)
    history = get_player_history(player["player_id"], limit=DETECT_LIMIT)
    if history is None:
        # Aktualizacja czasu mimo błędu API, inaczej gracz zostałby na początku kolejki (ORDER BY last_polled_at)
        db.execute_write(
            "UPDATE tracked_players SET last_polled_at = ? WHERE player_id = ?",
            (polled_at, player["player_id"]),
        )
        return 0

    items = finished_items(history)
    queued = 0

    for match in items:
        if match["finished_at"] <= last_seen:
            break
        if is_matchmaking(match):
            db.execute_write(
                "INSERT OR IGNORE INTO tracker_queue (match_id, finished_at, detected_at, detected_by) VALUES (?, ?, ?, ?)",
                (match["match_id"], match["finished_at"], polled_at, player["player_id"]),
            )
            queued += 1

    # Aktualizuje zakładkę ostatniego meczu (dowolnego trybu) oraz czas odpytania
    if items and items[0]["finished_at"] > last_seen:
        newest_match = items[0]
        db.execute_write(
            "UPDATE tracked_players SET last_seen_match = ?, last_seen_finished_at = ?, last_polled_at = ? WHERE player_id = ?",
            (newest_match["match_id"], newest_match["finished_at"], polled_at, player["player_id"]),
        )
    else:
        db.execute_write(
            "UPDATE tracked_players SET last_polled_at = ? WHERE player_id = ?",
            (polled_at, player["player_id"]),
        )

    # Aktywność liczona z najnowszego meczu 5v5 w odpowiedzi API, także takiego, który był już widziany wcześniej.
    # Sam last_elo_at nie wystarcza: za stary mecz nie dostaje migawki, więc last_elo_at stoi w miejscu, chociaż gracz gra
    matchmaking_5v5 = [item for item in items if is_matchmaking(item)]
    newest_mm_at = matchmaking_5v5[0]["finished_at"] if matchmaking_5v5 else 0

    # Wyłącza gracza, jeśli od ostatniego meczu 5v5, migawki ELO lub dodania minęło ponad inactive_hours
    last_activity_at = max(newest_mm_at, player["last_elo_at"] or 0, player["added_at"] or 0)
    if last_activity_at < polled_at - inactive_hours * 3600:
        db.execute_write(
            "UPDATE tracked_players SET active = 0, deactivated_at = ? WHERE player_id = ?",
            (polled_at, player["player_id"]),
        )

    return queued

# ============================================================================
# PRZETWARZANIE MECZU (migawki 10 graczy i rekonstrukcja ELO sprzed meczu)
# ============================================================================


def mark_queue(db: DBManager, match_id: str, status: str, note: str) -> None:
    """Zapisuje końcowy status meczu w tabeli tracker_queue (DONE, SKIPPED, FAILED)."""
    db.execute_write(
        "UPDATE tracker_queue SET status = ?, note = ?, processed_at = ?, attempts = attempts + 1 WHERE match_id = ?",
        (status, note, now(), match_id),
    )


def retry_or_fail(db: DBManager, match_id: str, attempts: int, note: str) -> None:
    """Zwiększa licznik prób w tracker_queue; przy osiągnięciu MAX_ATTEMPTS ustawia status FAILED."""
    if attempts + 1 >= MAX_ATTEMPTS:
        mark_queue(db, match_id, "FAILED", note)
    else:
        db.execute_write(
            "UPDATE tracker_queue SET attempts = attempts + 1, note = ? WHERE match_id = ?",
            (note, match_id),
        )


def exact_before(player: dict[str, Any], items: list[dict[str, Any]] | None, match_id: str, match_finished: int, raw_count: int | None = -1) -> int | None:
    """
    Zwraca dokładne ELO sprzed meczu (last_elo z poprzedniej migawki śledzonego gracza),
    jeśli historia potwierdza brak innych zakończonych meczów pomiędzy tamtą migawką a tym spotkaniem.
    """
    if items is None or raw_count is None:
        return None
    if player.get("last_elo") is None or player.get("last_elo_at") is None:
        return None
    if player["last_elo_at"] >= match_finished:
        return None

    others = [it for it in items if it["match_id"] != match_id]
    fetched_count = len(items) if raw_count == -1 else raw_count
    # Sprawdzenie, czy pobrane okno historii sięga co najmniej do czasu poprzedniej migawki
    covered = fetched_count < HISTORY_CHECK_LIMIT or (others and others[-1]["finished_at"] <= player["last_elo_at"])
    if not covered:
        return None

    if any(player["last_elo_at"] < it["finished_at"] < match_finished for it in others):
        return None

    return player["last_elo"]


def team_elo_before(members: list[MatchRoster], snaps: dict[str, dict[str, Any]], rating: int | None, counts_elo: bool) -> dict[str, int | None]:
    """
    Odtwarza ELO sprzed meczu dla 5 graczy jednej drużyny:
      delta = round(średnie_ELO_po_meczu - rating_drużyny_przed_meczem)
      elo_before = elo_after - delta
    Wymaga ważnej migawki (`ok == 1`) u wszystkich 5 graczy z drużyny.
    """
    empty: dict[str, int | None] = {m.player_id: None for m in members}
    afters = [snaps[m.player_id]["elo_after"] for m in members]

    if rating is None or len(members) != 5 or any(a is None for a in afters):
        return empty
    if not all(snaps[m.player_id]["ok"] for m in members):
        return empty

    delta = round(sum(afters) / 5 - rating)
    if abs(delta) > MAX_ELO_CHANGE:
        return empty
    if counts_elo and delta == 0:
        return empty

    return {m.player_id: snaps[m.player_id]["elo_after"] - delta for m in members}


def _collect_player_snapshots(roster: list[MatchRoster], match_id: str, delay: float) -> dict[str, dict[str, Any]]:
    """
    Pobiera migawki 10 uczestników meczu:
        Profil (ELO po meczu) i statystyki lifetime wszystkich graczy jak najszybciej po meczu.
        Historię (31 meczów) każdego gracza w celu weryfikacji ważności migawki (`ok`).

    Kolejność jest celowa: najpierw profile, potem historia. Jeśli historia pobrana po profilu pokazuje,
    że badany mecz jest nadal ostatni, to profil na pewno nie zawiera kolejnego meczu. Przy odwrotnej
    kolejności gracz mógłby skończyć mecz między jednym a drugim zapytaniem i nie byłoby tego widać.
    """
    snaps: dict[str, dict[str, Any]] = {}

    # pobranie aktualnych profili i statystyk lifetime
    for member in roster:
        snapshot_at = now()
        profile = get_player_by_player_id(member.player_id)
        pause(delay)
        lifetime = get_player_lifetime_stats(member.player_id)
        pause(delay)
        snaps[member.player_id] = {
            "profile": profile,
            "elo_after": profile_elo(profile),
            "level": profile_level(profile),
            "snapshot_at": snapshot_at,
            "matches": lifetime_matches(lifetime),
            "lifetime": lifetime,
            "ok": 0,
            "items": [],
            "raw_count": None,
            "hist": None,
        }

    #  weryfikacja w /history, czy gracz nie dograł kolejnego meczu
    for member in roster:
        hist = get_player_history(member.player_id, limit=HISTORY_CHECK_LIMIT)
        pause(delay)
        items = finished_items(hist)
        snap = snaps[member.player_id]
        snap["hist"] = hist
        snap["items"] = items
        snap["raw_count"] = len(hist.get("items", [])) if hist is not None else None
        snap["ok"] = int(bool(items) and items[0]["match_id"] == match_id)

    return snaps


def _build_roster_snapshots(match_id: str, parsed: Any, roster: list[MatchRoster], snaps: dict[str, dict[str, Any]], tracked: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int | None]]:
    """Wyznacza `elo_before` (z ratingu drużyny) i `elo_before_exact` (dla graczy śledzonych) oraz buduje wiersze migawek."""
    ratings = {
        "faction1": _safe_int(parsed.f1_rating),
        "faction2": _safe_int(parsed.f2_rating),
    }
    counts_elo = bool(parsed.calculate_elo)
    elo_before: dict[str, int | None] = {}
    for side in ("faction1", "faction2"):
        members = [r for r in roster if r.team == side]
        elo_before.update(team_elo_before(members, snaps, ratings[side], counts_elo=counts_elo))

    rows: list[dict[str, Any]] = []
    for member in roster:
        snap = snaps[member.player_id]
        exact = (
            exact_before(tracked[member.player_id], snap["items"], match_id, parsed.finished_at, raw_count=snap["raw_count"])
            if member.player_id in tracked
            else None
        )
        rows.append({
            "match_id": match_id,
            "player_id": member.player_id,
            "elo_after": snap["elo_after"],
            "elo_before": elo_before.get(member.player_id),
            "elo_before_exact": exact,
            "snapshot_at": snap["snapshot_at"],
            "snapshot_ok": snap["ok"],
        })

    return rows, elo_before


def _save_match_data(db: DBManager, match_id: str, parsed: Any, details: dict[str, Any], match_stats: dict[str, Any], roster: list[MatchRoster], snaps: dict[str, dict[str, Any]], rows: list[dict[str, Any]]) -> None:
    """Zapisuje przetworzony mecz, profile, historię kontekstową oraz migawki graczy do bazy SQLite."""
    save_collected_match(parsed, details, match_stats, db)
    for member in roster:
        snap = snaps[member.player_id]
        if snap["profile"]:
            parsed_profile = replace(parse_player_profile(snap["profile"], lifetime_stats=snap["lifetime"]), stats_json=None)
            save_player_profile(parsed_profile, parse_friends(snap["profile"]), db, fetched_at=snap["snapshot_at"])
        if snap["hist"]:
            save_history_context(parse_history_context(member.player_id, snap["hist"]), db)
            save_history_rosters(parse_history_rosters(snap["hist"]), db)
        if snap["ok"] and snap["lifetime"]:
            save_lifetime_snapshot(member.player_id, snap["lifetime"], db, fetched_at=snap["snapshot_at"], match_id=match_id)

    save_roster_snapshots(rows, db)


def _update_tracked_elo(db: DBManager, roster: list[MatchRoster], snaps: dict[str, dict[str, Any]], tracked: dict[str, dict[str, Any]]) -> None:
    """Aktualizuje punkt odniesienia (last_elo, last_elo_at, last_matches) śledzonych graczy obecnych w meczu."""
    for member in roster:
        snap = snaps[member.player_id]
        if member.player_id not in tracked or snap["elo_after"] is None:
            continue
        db.execute_write(
            """
            UPDATE tracked_players
            SET last_elo = ?, last_elo_at = ?, last_matches = ?, level_band = COALESCE(?, level_band)
            WHERE player_id = ?
            """,
            (snap["elo_after"], snap["snapshot_at"], snap["matches"], snap["level"], member.player_id),
        )


def process_match(db: DBManager, match_id: str, attempts: int, delay: float) -> str:
    """
    Pobiera pełny zestaw danych o meczu z kolejki i zapisuje go do Strefy 2 (Point-in-Time Store):
    - Krok A: Pobiera szczegóły i statystyki meczu, parsuje je przez `parse_match_details` (parsers.py).
    - Krok B i C: Pobiera migawki profili, lifetime i historii 10 graczy oraz weryfikuje `snapshot_ok`.
    - Krok D: Wylicza `elo_before` oraz `elo_before_exact` dla wszystkich uczestników.
    - Krok E: Zapisuje dane do bazy SQLite przez funkcje z `repository.py`.
    - Krok F: Aktualizuje punkt odniesienia (`last_elo`) śledzonych graczy w `tracked_players`.
    """
    if db.fetch_one("SELECT 1 FROM collected_matches WHERE match_id = ?", (match_id,)):
        mark_queue(db, match_id, "DONE", "mecz był już w bazie")
        return "DONE"

    # --- Krok A: Pobranie i walidacja meczu ---
    details = get_match_details(match_id)
    pause(delay)
    if not details:
        retry_or_fail(db, match_id, attempts, "brak szczegółów meczu")
        return "WAITING"

    status = str(details.get("status", "")).upper()
    if status in ("CANCELLED", "ABORTED"):
        mark_queue(db, match_id, "SKIPPED", f"status {status}")
        return "SKIPPED"
    if status != "FINISHED":
        retry_or_fail(db, match_id, attempts, f"status {status}")
        return "WAITING"
    if _safe_int(details.get("best_of"), 0) != 1 or details.get("competition_type") != "matchmaking":
        mark_queue(db, match_id, "SKIPPED", "nie BO1 / nie matchmaking")
        return "SKIPPED"

    match_stats = get_match_stats(match_id)
    pause(delay)
    if not match_stats:
        retry_or_fail(db, match_id, attempts, "statystyki meczu jeszcze niedostępne")
        return "WAITING"

    try:
        parsed = parse_match_details(details, history_item={"game_mode": "5v5"}, match_stats=match_stats)
    except ValueError as e:
        mark_queue(db, match_id, "SKIPPED", f"walidacja: {e}")
        return "SKIPPED"

    roster = parse_roster(details)
    tracked = {tp["player_id"]: tp for tp in tracked_rows(db, "1 = 1")}

    # --- Kroki B–F: Migawki, rekonstrukcja ELO, zapis i aktualizacja puli ---
    snaps = _collect_player_snapshots(roster, match_id, delay)
    rows, elo_before = _build_roster_snapshots(match_id, parsed, roster, snaps, tracked)
    _save_match_data(db, match_id, parsed, details, match_stats, roster, snaps, rows)
    _update_tracked_elo(db, roster, snaps, tracked)

    ok_count = sum(s["ok"] for s in snaps.values())
    teams_with_elo = sum(
        1 for side in ("faction1", "faction2")
        if all(elo_before.get(r.player_id) is not None for r in roster if r.team == side)
    )
    mark_queue(db, match_id, "DONE", f"migawki ważne {ok_count}/10, ELO przed: {teams_with_elo}/2 drużyny")
    return "DONE"


def process_queue(db: DBManager, min_delay: int, delay: float, limit: int | None = None) -> dict[str, int]:
    """
    Obsługuje gotowe mecze z tracker_queue od najnowszego (DESC), aby migawki były jak najświeższe.
    Mecze starsze niż MAX_MATCH_AGE_MINUTES najpierw dostają SKIPPED (bez zapytań do API). Przy pierwszym
    uruchomieniu po przerwie zamyka to od razu wszystkie stare wpisy WAITING.
    """
    current_time = now()
    # Mecze starsze niż MAX_MATCH_AGE_MINUTES (wykryte za późno) dostają SKIPPED
    # Status SKIPPED zamiast DELETE zachowuje w tracker_queue informację ile meczów odpadło
    db.execute_write(
        "UPDATE tracker_queue SET status = 'SKIPPED', note = ?, processed_at = ? WHERE status = 'WAITING' AND finished_at < ?",
        (f"za stary na migawkę (> {MAX_MATCH_AGE_MINUTES} min)", current_time, current_time - MAX_MATCH_AGE_MINUTES * 60),
    )

    ready_before = current_time - min_delay

    query = (
        "SELECT match_id, attempts FROM tracker_queue "
        "WHERE status = 'WAITING' AND finished_at <= ? "
        "ORDER BY finished_at DESC"
    )
    params: tuple[Any, ...] = (ready_before,)
    if limit is not None:
        query += " LIMIT ?"
        params = (ready_before, limit)

    due = db.fetch_all(query, params)
    result: dict[str, int] = {}
    for match_id, attempts in due:
        try:
            st = process_match(db, match_id, attempts, delay)
        except Exception as e:
            logger.exception(f"Błąd przy meczu {match_id}: {e}")
            retry_or_fail(db, match_id, attempts, f"wyjątek: {e}")
            st = "ERROR"
        result[st] = result.get(st, 0) + 1
    return result


# ============================================================================
# WZBOGACANIE HISTORII 30 MECZÓW (moduł enrich_history.py)
# ============================================================================

def enrich_some(db: DBManager, limit: int, delay: float) -> int:
    """
    Pobiera historię ostatnich 30 gier (tabela `player_history`) dla maksymalnie
    `limit` spotkań ze statusem PENDING i zwraca liczbę przetworzonych meczów.
    """
    if limit <= 0:
        return 0

    pending_matches = get_pending_matches(db, limit=limit)
    for match_id, started_at in pending_matches:
        enrich_single_match(match_id, started_at, db, delay=delay)

    return len(pending_matches)


# ============================================================================
# RAPORTOWANIE STATUSU I GŁÓWNA PĘTLA TRACKERA
# ============================================================================


def print_status(db: DBManager) -> None:
    """
    Wypisuje podstawowe statystyki działania trackera: obsadzenie poziomów, stan kolejki oraz liczbę zebranych meczów.
    Do tego dwie liczby do pilnowania jakości: co kolejka załatwiła w ostatniej godzinie i jak dobre są migawki
    w ostatnich 200 meczach (cel ze specyfikacji: 10/10 w ponad 95% meczów, średnio poniżej 20 min od końca meczu).
    """
    counts = active_per_level(db)
    queue_counts = dict(db.fetch_all("SELECT status, COUNT(*) FROM tracker_queue GROUP BY status"))
    total_matches, history_done = db.fetch_one(
        "SELECT COUNT(*), COALESCE(SUM(history_status = 'DONE'), 0) FROM collected_matches"
    )

    # Rosnące SKIPPED w ostatniej godzinie (poza pierwszą godziną po starcie) znaczy, że tracker nie nadąża z pulą graczy
    done_hour, skipped_hour = db.fetch_one(
        "SELECT COALESCE(SUM(status = 'DONE'), 0), COALESCE(SUM(status = 'SKIPPED'), 0) FROM tracker_queue WHERE processed_at >= ?",
        (now() - 3600,),
    )

    # Jeden wiersz na mecz: ilu graczy ma ważną migawkę i ile sekund minęło od końca meczu do pierwszej migawki.
    # 200 ostatnich meczów to mniej więcej godzina zbierania, więc starsze wyniki nie przykryją bieżącego problemu
    recent = db.fetch_all(
        """
        SELECT SUM(mr.snapshot_ok), MIN(mr.snapshot_at) - cm.finished_at
        FROM (SELECT match_id, finished_at FROM collected_matches ORDER BY finished_at DESC LIMIT 200) AS cm
        JOIN match_rosters AS mr ON mr.match_id = cm.match_id
        GROUP BY cm.match_id
        """
    )
    full_ok = sum(1 for ok_count, _ in recent if ok_count == 10)
    delays_min = [seconds / 60 for _, seconds in recent if seconds is not None]

    logger.info(f"Śledzeni na poziomach 1-10: {list(counts.values())} (razem {sum(counts.values())})")
    logger.info(f"Kolejka: {queue_counts}")
    logger.info(f"Ostatnia godzina: obsłużone mecze {done_hour}, pominięte (SKIPPED) {skipped_hour}")
    logger.info(f"Zebrane mecze: {total_matches} (z historią 30 gier: {history_done})")
    if recent and delays_min:
        logger.info(
            f"Ostatnie {len(recent)} meczów: ważne migawki 10/10 w {full_ok} ({100 * full_ok / len(recent):.0f}%), "
            f"średnio {sum(delays_min) / len(delays_min):.0f} min od końca meczu do migawki"
        )


def _poll_due_players(db: DBManager, poll_interval: int, min_delay: int, inactive_hours: int, delay: float) -> None:
    """Odpytuje aktywnych graczy wymagających sprawdzenia i na bieżąco przetwarza drobne paczki z kolejki."""
    # Najdawniej sprawdzani idą pierwsi (NULL, czyli "jeszcze nigdy", SQLite stawia na początku). Dziś tę kolejność daje
    # już indeks idx_tracked_poll, ORDER BY ją gwarantuje: przy spóźnionym obiegu nie czekają zawsze ci sami z końca listy
    due_players = tracked_rows(
        db,
        "active = 1 AND (last_polled_at IS NULL OR last_polled_at <= ?) ORDER BY last_polled_at",
        (now() - poll_interval,),
    )
    for player in due_players:
        try:
            poll_player(db, player, inactive_hours)
        except Exception as e:
            logger.exception(f"Błąd przy sprawdzaniu gracza {player['nickname']}: {e}")
        pause(delay)
        # Przetwarzanie małych paczek już w trakcie odpytywania minimalizuje opóźnienie migawek po meczu
        process_queue(db, min_delay, delay, limit=QUEUE_BATCH_IN_POLL)


def run_tracker(per_level: int, poll_minutes: float, min_delay_minutes: float, inactive_hours: int, enrich_per_cycle: int, max_new_per_cycle: int, delay: float, idle_seconds: float, max_cycles: int | None = None) -> None:
    """
    Pętla trackera. W każdym obiegu uzupełnia pulę graczy, sprawdza ich ostatnie mecze, obsługuje kolejkę
    i dociąga historię 30 gier, a co godzinę wypisuje raport. max_cycles jest dla testów (None = do Ctrl+C).
    """
    global _seeds_todo
    db = DBManager()
    db.init_database()
    _seeds_todo = None
    _skip_this_run.clear()

    # Ponowienie meczów, dla których wzbogacanie historii zakończyło się błędem w poprzednim uruchomieniu
    db.execute_write("UPDATE collected_matches SET history_status = 'PENDING' WHERE history_status = 'FAILED'")

    poll_interval = int(poll_minutes * 60)
    min_delay = int(min_delay_minutes * 60)
    cycle = 0
    last_report = 0

    logger.info(f"Start śledzenia: {per_level} graczy na poziom, sprawdzanie co {poll_minutes} min (Ctrl+C kończy).")
    try:
        while True:
            try:
                replenish(db, per_level, max_new_per_cycle, delay, inactive_hours)
                _poll_due_players(db, poll_interval, min_delay, inactive_hours, delay)
                process_queue(db, min_delay, delay, limit=QUEUE_BATCH_IN_CYCLE) # Limit, bo w czasie obsługi kolejki nikt nie sprawdza graczy, a ich nowe mecze się starzeją
                enrich_some(db, enrich_per_cycle, delay)

                current_time = now()
                if current_time - last_report >= 3600:
                    print_status(db)
                    last_report = current_time
            except Exception as e:
                logger.exception(f"Błąd w cyklu śledzenia: {e}")

            cycle += 1
            if max_cycles is not None and cycle >= max_cycles:
                break
            pause(idle_seconds)
    except KeyboardInterrupt:
        logger.warning("Zatrzymano (Ctrl+C). Kolejka zostaje w bazie, po ponownym uruchomieniu tracker zacznie od niej.")
    finally:
        print_status(db)


def main() -> None:
    parser = argparse.ArgumentParser(description="Śledzenie graczy FACEIT i zbieranie meczów z ELO sprzed meczu.")
    parser.add_argument("--per-level", type=int, default=40, help="Liczba śledzonych graczy na każdy poziom 1-10 (domyślnie 40).")
    parser.add_argument("--poll-minutes", type=float, default=5, help="Co ile minut sprawdzać historię gracza (domyślnie 5).")
    parser.add_argument("--min-delay-minutes", type=float, default=5, help="Ile minut po końcu meczu robić migawkę (domyślnie 5).")
    parser.add_argument("--inactive-hours", type=int, default=72, help="Po ilu godzinach bez meczów matchmakingu gracz wypada z puli (domyślnie 72).")
    parser.add_argument("--enrich-per-cycle", type=int, default=1, help="Ile meczów na cykl uzupełnić o historię 30 meczów (0 = wyłączone).")
    parser.add_argument("--max-new-per-cycle", type=int, default=10, help="Ilu nowych graczy dodać do puli w jednym cyklu.")
    parser.add_argument("--delay", type=float, default=0.01, help="Opóźnienie między zapytaniami w sekundach.")
    parser.add_argument("--idle-seconds", type=float, default=5, help="Przerwa między cyklami w sekundach.")
    parser.add_argument("--status", action="store_true", help="Pokaż podsumowanie i zakończ.")
    args = parser.parse_args()

    # Mecz staje się gotowy po --min-delay-minutes, a po MAX_MATCH_AGE_MINUTES jest pomijany.
    # Przy opóźnieniu MAX_MATCH_AGE_MINUTES (30 min) lub więcej każdy mecz zostałby pominięty, zanim byłby gotowy, i tracker nie zebrałby nic
    if args.min_delay_minutes >= MAX_MATCH_AGE_MINUTES:
        parser.error(f"--min-delay-minutes musi być mniejsze niż {MAX_MATCH_AGE_MINUTES}")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler("tracker.log", encoding="utf-8")],
    )

    if args.status:
        db = DBManager()
        db.init_database()
        print_status(db)
        return

    run_tracker(
        args.per_level,
        args.poll_minutes,
        args.min_delay_minutes,
        args.inactive_hours,
        args.enrich_per_cycle,
        args.max_new_per_cycle,
        args.delay,
        args.idle_seconds,
    )


if __name__ == "__main__":
    main()