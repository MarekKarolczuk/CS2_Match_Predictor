"""
track.py — zbieranie meczów FACEIT przez śledzenie graczy, od pustej bazy.

Jak działa:
  1. Start: gracze z seeds.py (nick -> player_id przez API). Do puli trafia ten, kto grał matchmaking 5v5
     w ostatnim tygodniu, po --per-level osób na każdy poziom 1-10 (poziom z profilu, nie z koszyka w seeds.py).
  2. Pula rośnie sama: gracze z zebranych meczów (głównie przeciwnicy śledzonych) zajmują wolne miejsca.
     Gracz bez meczów matchmakingu przez --inactive-hours wypada z puli, a na jego miejsce wchodzi nowy.
     Gdy po awansach na jakimś poziomie jest za dużo graczy, wypadają ci, którzy najdawniej grali.
  3. Co --poll-minutes sprawdza każdemu graczowi /players/{id}/history (1 zapytanie).
     Nowy mecz matchmakingu 5v5 trafia do kolejki.
  4. Po --min-delay-minutes od końca meczu zapisuje mecz i robi migawkę wszystkich 10 graczy:
     profil (ELO po meczu) i lifetime.
  5. Kontrola: /players/{id}/history każdego gracza. Jeśli ostatnim zakończonym meczem jest ten mecz,
     migawka jest ważna (snapshot_ok = 1). Z tej samej odpowiedzi zapisuje poziomy i składy 30 poprzednich meczów.
  6. ELO przed meczem = ELO po meczu - zmiana ELO drużyny,
     zmiana ELO drużyny = średnie ELO po meczu 5 graczy - rating drużyny (średnie ELO sprzed meczu).
     FACEIT dodaje małą korektę za indywidualny wkład, więc wynik jest dokładny z tolerancją kilku punktów.
     Dla śledzonych graczy znamy dokładne ELO przed (elo_before_exact) z poprzedniej migawki: to kontrola wzoru.
  7. Lifetime przed meczem liczysz w analizie: migawka (lifetime_snapshots.match_id) minus statystyki meczu.
  8. Historię 30 meczów sprzed meczu (player_history) dociąga enrich_history.py: tutaj --enrich-per-cycle meczów na cykl.

Program ma działać bez przerwy: po restarcie wraca do pracy ze stanem z bazy.

Uruchomienie (z katalogu projektu, seeds.py obok tego pliku):
 python -m src.collect.track --per-level 40
 python -m src.collect.track --status          # podsumowanie i koniec
"""
import argparse
import itertools
import logging
import sys
import time
from dataclasses import replace
from typing import Any, Dict, Iterator, List, Optional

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

HISTORY_CHECK_LIMIT = 31      # mecz docelowy + 30 poprzednich (poziomy do history_context, składy do history_rosters)
DETECT_LIMIT = 5              # przy zwykłym sprawdzaniu wystarczy kilka ostatnich meczów
CATCHUP_LIMIT = 50            # po przerwie: gdy wszystkie 5 ostatnich meczów jest nowych, doczytaj więcej
MAX_ATTEMPTS = 6              # tyle razy próbuje pobrać mecz, zanim oznaczy FAILED
MAX_ELO_CHANGE = 70           # większa "zmiana ELO drużyny" oznacza błąd danych -> ELO przed = NULL
ACTIVE_DAYS_ON_ADD = 7        # dodaje tylko graczy, którzy grali matchmaking w ostatnim tygodniu
RECHECK_INACTIVE_DAYS = 7     # po tylu dniach nieaktywny gracz (active = 0) może wrócić do puli kandydatów
QUEUE_BATCH_IN_POLL = 2       # maks. liczba meczów z kolejki obsługiwana między sprawdzeniami dwóch graczy


# ============================================================================
# Czas (osobne funkcje, żeby testy mogły podmienić zegar)
# ============================================================================

def now() -> int:
    return int(time.time())


def pause(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)


# ============================================================================
# Pomocnicze
# ============================================================================

def finished_items(history_response: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Zakończone mecze z /players/{id}/history, od najnowszego."""
    if not history_response:
        return []
    items = [it for it in history_response.get("items", []) if str(it.get("status", "")).lower() == "finished"]
    for it in items:
        it["finished_at"] = _safe_int(it.get("finished_at"), 0)
    return sorted(items, key=lambda it: it["finished_at"], reverse=True)


def is_matchmaking(item: Dict[str, Any]) -> bool:
    """Mecz z kolejki matchmakingu 5v5 (bez hubów, FPL, turniejów i wingmana)."""
    return item.get("game_mode") == "5v5" and item.get("competition_type") == "matchmaking"


def profile_elo(profile: Optional[Dict[str, Any]]) -> Optional[int]:
    if not profile:
        return None
    return _safe_int(((profile.get("games") or {}).get("cs2") or {}).get("faceit_elo"))


def profile_level(profile: Optional[Dict[str, Any]]) -> Optional[int]:
    if not profile:
        return None
    return _level(((profile.get("games") or {}).get("cs2") or {}).get("skill_level"))


def tracked_rows(db: DBManager, where: str = "active = 1", params: tuple = ()) -> List[Dict[str, Any]]:
    cols = ["player_id", "nickname", "last_seen_match", "added_at", "level_band", "last_elo", "last_elo_at",
            "last_matches", "last_seen_finished_at", "last_polled_at", "active"]
    rows = db.fetch_all(f"SELECT {', '.join(cols)} FROM tracked_players WHERE {where}", params)
    return [dict(zip(cols, r)) for r in rows]


# ============================================================================
# KROK 1: PULA ŚLEDZONYCH GRACZY
# ============================================================================

# stan jednego uruchomienia programu (run_tracker zeruje go przy starcie)
_skip_this_run: set = set()                 # gracze pominięci do końca uruchomienia (poziom ma komplet, brak odpowiedzi API)
_seeds_todo: Optional[List[str]] = None     # seedy, których jeszcze nie sprawdzono


def active_per_level(db: DBManager) -> Dict[int, int]:
    counts = {lvl: 0 for lvl in range(1, 11)}
    for lvl, n in db.fetch_all("SELECT level_band, COUNT(*) FROM tracked_players WHERE active = 1 GROUP BY level_band"):
        if lvl in counts:
            counts[lvl] = n
    return counts


def seed_candidates(db: DBManager, delay: float) -> Iterator[Dict[str, Any]]:
    """
    Gracze z seeds.py, których jeszcze nie ma w aktywnej puli (lub minęła karencja po dezaktywacji).
    Każdy seed jest sprawdzany najwyżej raz na uruchomienie programu.
    """
    global _seeds_todo
    cutoff = now() - RECHECK_INACTIVE_DAYS * 86400
    if _seeds_todo is None:
        known = {
            str(n).lower()
            for (n,) in db.fetch_all(
                "SELECT nickname FROM tracked_players WHERE active = 1 OR (deactivated_at IS NOT NULL AND deactivated_at >= ?)",
                (cutoff,),
            )
        }
        _seeds_todo = [n for n in dict.fromkeys(ALL_SEEDS) if n.lower() not in known]
    while _seeds_todo:
        nick = _seeds_todo.pop(0)
        profile = get_player_by_nickname(nick)
        pause(delay)
        player_id = (profile or {}).get("player_id")
        if not player_id:
            logger.warning(f"Seed {nick}: API nie zwraca gracza o takim nicku, pomijam.")
            continue
        if db.fetch_one(
            "SELECT 1 FROM tracked_players WHERE player_id = ? AND (active = 1 OR (deactivated_at IS NOT NULL AND deactivated_at >= ?))",
            (player_id, cutoff),
        ):
            continue    # już aktywny lub niedawno wykluczony
        yield {"player_id": player_id, "nickname": profile.get("nickname") or nick, "level": None}


def candidates(db: DBManager, limit: int = 3000) -> Iterator[Dict[str, Any]]:
    """
    Gracze z najnowszych zebranych meczów, którzy nie są obecnie śledzeni
    (lub zostali wyłączeni dawniej niż RECHECK_INACTIVE_DAYS dni temu).
    Pomija kolegów z drużyny śledzonych graczy (party), bierze np. ich przeciwników.
    """
    newest = db.fetch_one("SELECT MAX(finished_at) FROM collected_matches")[0]
    if newest is None:
        return
    inactive_cutoff = now() - RECHECK_INACTIVE_DAYS * 86400
    rows = db.fetch_all(
        """
        SELECT mr.player_id, pc.nickname, mr.skill_level, pc.skill_level, pc.cached_at, cm.finished_at
        FROM match_rosters mr
        JOIN collected_matches cm ON cm.match_id = mr.match_id
        JOIN players_cache pc ON pc.player_id = mr.player_id
        LEFT JOIN tracked_players tp ON tp.player_id = mr.player_id
        WHERE (tp.player_id IS NULL OR (tp.active = 0 AND (tp.deactivated_at IS NULL OR tp.deactivated_at < ?)))
          AND cm.finished_at >= ?
          -- bez kolegów z drużyny śledzonych graczy: to często ich party, grałyby te same mecze
          AND NOT EXISTS (
              SELECT 1 FROM match_rosters mr2
              JOIN tracked_players tp2 ON tp2.player_id = mr2.player_id AND tp2.active = 1
              WHERE mr2.match_id = mr.match_id AND mr2.team = mr.team AND mr2.player_id != mr.player_id
          )
        ORDER BY cm.finished_at DESC
        LIMIT ?
        """,
        (inactive_cutoff, newest - 3 * 86400, limit),
    )
    seen = set()
    for pid, nick, roster_lvl, cache_lvl, cached_at, fin in rows:
        if pid in seen:
            continue
        seen.add(pid)
        # poziom z profilu, jeśli profil pobrano po tym meczu, inaczej poziom z meczu
        lvl = cache_lvl if (cache_lvl and cached_at and cached_at >= fin) else roster_lvl
        if lvl:
            yield {"player_id": pid, "nickname": nick, "level": lvl}


def add_tracked_player(db: DBManager, player_id: str, nickname: str, delay: float,
                       allowed_levels: Optional[set] = None) -> Optional[int]:
    """
    Dodaje gracza do puli: migawka startowa (profil + lifetime) i ostatni znany mecz.
    Zwraca jego obecny poziom albo None, jeśli gracz nie gra matchmakingu, jego poziom ma już komplet
    (allowed_levels) albo API nie odpowiada.
    """
    hist = get_player_history(player_id, limit=DETECT_LIMIT)
    pause(delay)
    if hist is None:
        return None     # API nie odpowiada: nie oznaczamy gracza, spróbujemy przy kolejnym uruchomieniu
    items = finished_items(hist)
    mm = [it for it in items if is_matchmaking(it)]
    if not mm or mm[0]["finished_at"] < now() - ACTIVE_DAYS_ON_ADD * 86400:
        # nie grał matchmakingu 5v5 w ostatnim tygodniu: zapisz jako nieaktywnego z bieżącą datą dezaktywacji
        t_now = now()
        with db.transaction() as cur:
            cur.execute("INSERT OR IGNORE INTO players_cache (player_id, nickname) VALUES (?, ?)", (player_id, nickname))
            cur.execute(
                """
                INSERT INTO tracked_players (player_id, nickname, added_at, active, deactivated_at)
                VALUES (?, ?, ?, 0, ?)
                ON CONFLICT(player_id) DO UPDATE SET active = 0, deactivated_at = excluded.deactivated_at
                """,
                (player_id, nickname, t_now, t_now),
            )
        return None

    t = now()
    profile = get_player_by_player_id(player_id)
    pause(delay)
    lifetime = get_player_lifetime_stats(player_id)
    pause(delay)
    level = profile_level(profile)
    if not profile or level is None:
        return None
    if allowed_levels is not None and level not in allowed_levels:
        return None     # awansował/spadł na poziom, który ma już komplet

    parsed = replace(parse_player_profile(profile, lifetime_stats=lifetime), stats_json=None)
    save_player_profile(parsed, parse_friends(profile), db, fetched_at=t)
    save_lifetime_snapshot(player_id, lifetime, db, fetched_at=t)
    db.execute_write(
        """
        INSERT OR REPLACE INTO tracked_players
            (player_id, nickname, last_seen_match, added_at, level_band, last_elo, last_elo_at, last_matches,
             last_seen_finished_at, last_polled_at, active, deactivated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, NULL)
        """,
        (player_id, profile.get("nickname") or nickname, items[0]["match_id"], t, level, profile_elo(profile), t,
         lifetime_matches(lifetime), items[0]["finished_at"], t),
    )
    return level


def replenish(db: DBManager, per_level: int, max_new: int, delay: float, inactive_hours: int = 72) -> int:
    """
    Pilnuje per_level graczy na każdym poziomie 1-10.
    Za dużo (ktoś awansował albo spadł na ten poziom): wypadają ci, którzy najdawniej grali.
    Za mało: dochodzą nowi, najpierw seedy, potem gracze z zebranych meczów.
    """
    counts = active_per_level(db)
    for lvl, n in counts.items():
        if n > per_level:
            extra = tracked_rows(db, "active = 1 AND level_band = ? ORDER BY last_elo_at LIMIT ?", (lvl, n - per_level))
            for tp in extra:
                # ostatnie sprawdzenie historii: mecz skończony od poprzedniego sprawdzenia trafi jeszcze do kolejki
                poll_player(db, tp, inactive_hours)
                pause(delay)
                db.execute_write("UPDATE tracked_players SET active = 0, deactivated_at = ? WHERE player_id = ?",
                                 (now(), tp["player_id"]))
    missing = {lvl: per_level - n for lvl, n in counts.items() if n < per_level}
    if not missing or max_new <= 0:
        return 0
    added = 0
    for cand in itertools.chain(seed_candidates(db, delay), candidates(db)):
        if cand["player_id"] in _skip_this_run:
            continue
        if cand["level"] is not None and cand["level"] not in missing:
            continue
        level = add_tracked_player(db, cand["player_id"], cand["nickname"], delay, allowed_levels=set(missing))
        if level is None:
            _skip_this_run.add(cand["player_id"])
            continue
        added += 1
        missing[level] -= 1
        if missing[level] <= 0:
            del missing[level]
        # warunek na końcu pętli: nie pobieramy kolejnego kandydata (np. seeda), którego i tak byśmy nie dodali
        if added >= max_new or not missing:
            break
    if added:
        logger.info(f"Dodano do śledzenia {added} graczy. Aktywni na poziomach 1-10: {list(active_per_level(db).values())}")
    return added


# ============================================================================
# KROK 2: SPRAWDZANIE HISTORII (wykrywanie nowych meczów)
# ============================================================================

def poll_player(db: DBManager, tp: Dict[str, Any], inactive_hours: int) -> int:
    """Sprawdza historię jednego gracza; nowe mecze matchmakingu 5v5 dodaje do kolejki."""
    t = now()
    hist = get_player_history(tp["player_id"], limit=DETECT_LIMIT)
    if hist is None:
        db.execute_write("UPDATE tracked_players SET last_polled_at = ? WHERE player_id = ?", (t, tp["player_id"]))
        return 0

    items = finished_items(hist)
    last_seen = tp["last_seen_finished_at"] or 0
    # po przerwie w pracy programu gracz mógł rozegrać więcej niż 5 meczów: doczytaj dłuższą listę
    if len(items) >= DETECT_LIMIT and items[-1]["finished_at"] > last_seen:
        more = get_player_history(tp["player_id"], limit=CATCHUP_LIMIT)
        if more is not None:
            items = finished_items(more)
    queued = 0
    newest_mm = 0
    for it in items:
        if it["finished_at"] <= last_seen:
            break
        if is_matchmaking(it):
            db.execute_write(
                "INSERT OR IGNORE INTO tracker_queue (match_id, finished_at, detected_at, detected_by) VALUES (?, ?, ?, ?)",
                (it["match_id"], it["finished_at"], t, tp["player_id"]),
            )
            queued += 1
            newest_mm = max(newest_mm, it["finished_at"])

    if items and items[0]["finished_at"] > last_seen:
        last_seen = items[0]["finished_at"]
        db.execute_write(
            "UPDATE tracked_players SET last_seen_match = ?, last_seen_finished_at = ?, last_polled_at = ? WHERE player_id = ?",
            (items[0]["match_id"], last_seen, t, tp["player_id"]),
        )
    else:
        db.execute_write("UPDATE tracked_players SET last_polled_at = ? WHERE player_id = ?", (t, tp["player_id"]))

    # brak meczów matchmakingu przez inactive_hours -> wypada z puli (replenish dobierze kogoś na jego poziom).
    reference = max(newest_mm, tp["last_elo_at"] or 0, tp["added_at"] or 0)
    if reference < t - inactive_hours * 3600:
        db.execute_write(
            "UPDATE tracked_players SET active = 0, deactivated_at = ? WHERE player_id = ?", (t, tp["player_id"])
        )
    return queued


# ============================================================================
# KROK 3: MIGAWKA MECZU
# ============================================================================

def mark_queue(db: DBManager, match_id: str, status: str, note: str) -> None:
    db.execute_write(
        "UPDATE tracker_queue SET status = ?, note = ?, processed_at = ?, attempts = attempts + 1 WHERE match_id = ?",
        (status, note, now(), match_id),
    )


def retry_or_fail(db: DBManager, match_id: str, attempts: int, note: str) -> None:
    if attempts + 1 >= MAX_ATTEMPTS:
        mark_queue(db, match_id, "FAILED", note)
    else:
        db.execute_write("UPDATE tracker_queue SET attempts = attempts + 1, note = ? WHERE match_id = ?", (note, match_id))


def exact_before(
    tp: Dict[str, Any],
    items: Optional[List[Dict[str, Any]]],
    match_id: str,
    match_finished: int,
    raw_count: Optional[int] = -1,
) -> Optional[int]:
    """
    Dokładne ELO przed meczem śledzonego gracza: ELO z jego poprzedniej migawki, o ile
    między tą migawką a końcem meczu nie skończył się żaden inny jego mecz.
    Gdy API /history nie odpowiedziało (items is None lub raw_count is None), zwraca None.
    """
    if items is None or raw_count is None:
        return None
    if tp.get("last_elo") is None or tp.get("last_elo_at") is None:
        return None
    if tp["last_elo_at"] >= match_finished:
        return None
    others = [it for it in items if it["match_id"] != match_id]
    fetched_count = len(items) if raw_count == -1 else raw_count
    covered = fetched_count < HISTORY_CHECK_LIMIT or (others and others[-1]["finished_at"] <= tp["last_elo_at"])
    if not covered:
        return None
    if any(tp["last_elo_at"] < it["finished_at"] < match_finished for it in others):
        return None
    return tp["last_elo"]


def team_elo_before(members: List[Any], snaps: Dict[str, Dict[str, Any]], rating: Optional[int],
                    counts_elo: bool) -> Dict[str, Optional[int]]:
    """ELO przed meczem dla 5 graczy drużyny albo None, jeśli brakuje choć jednej ważnej migawki."""
    empty = {m.player_id: None for m in members}
    afters = [snaps[m.player_id]["elo_after"] for m in members]
    if rating is None or len(members) != 5 or any(a is None for a in afters):
        return empty
    if not all(snaps[m.player_id]["ok"] for m in members):
        return empty
    delta = round(sum(afters) / 5 - rating)
    if abs(delta) > MAX_ELO_CHANGE:
        return empty
    # zmiana 0 w meczu liczonym do ELO = profil jeszcze bez aktualizacji; reguła nie zależy od wyniku meczu
    if counts_elo and delta == 0:
        return empty
    return {m.player_id: snaps[m.player_id]["elo_after"] - delta for m in members}


def process_match(db: DBManager, match_id: str, attempts: int, delay: float) -> str:
    """Zapisuje mecz, robi migawkę 10 graczy i wylicza ELO przed meczem. Zwraca status kolejki."""
    if db.fetch_one("SELECT 1 FROM collected_matches WHERE match_id = ?", (match_id,)):
        mark_queue(db, match_id, "DONE", "mecz był już w bazie")
        return "DONE"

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

    # 1) migawki: profil (ELO po meczu) i lifetime wszystkich 10 graczy (najpierw pobieramy dane z sieci)
    snaps: Dict[str, Dict[str, Any]] = {}
    for r in roster:
        t = now()
        profile = get_player_by_player_id(r.player_id)
        pause(delay)
        lifetime = get_player_lifetime_stats(r.player_id)
        pause(delay)
        snaps[r.player_id] = {
            "profile": profile,
            "elo_after": profile_elo(profile),
            "level": profile_level(profile),
            "snapshot_at": t,
            "matches": lifetime_matches(lifetime),
            "lifetime": lifetime,
            "ok": 0,
            "items": [],
            "raw_count": None,
            "hist": None,
        }

    # 2) kontrola: czy ostatni zakończony mecz gracza to ten mecz (dopiero PO migawce)
    for r in roster:
        hist = get_player_history(r.player_id, limit=HISTORY_CHECK_LIMIT)
        pause(delay)
        items = finished_items(hist)
        snaps[r.player_id]["hist"] = hist
        snaps[r.player_id]["items"] = items
        snaps[r.player_id]["raw_count"] = len(hist.get("items", [])) if hist is not None else None
        snaps[r.player_id]["ok"] = int(bool(items) and items[0]["match_id"] == match_id)

    # 3) ELO przed meczem (wyliczane w pamięci przed zapisem meczu do bazy)
    teams = details.get("teams") or {}
    elo_before: Dict[str, Optional[int]] = {}
    for side in ("faction1", "faction2"):
        members = [r for r in roster if r.team == side]
        rating = _safe_int(((teams.get(side) or {}).get("stats") or {}).get("rating"))
        elo_before.update(team_elo_before(members, snaps, rating, counts_elo=bool(details.get("calculate_elo"))))

    rows = []
    for r in roster:
        s = snaps[r.player_id]
        exact = (
            exact_before(tracked[r.player_id], s["items"], match_id, parsed.finished_at, raw_count=s["raw_count"])
            if r.player_id in tracked
            else None
        )
        rows.append({
            "match_id": match_id,
            "player_id": r.player_id,
            "elo_after": s["elo_after"],
            "elo_before": elo_before.get(r.player_id),
            "elo_before_exact": exact,
            "snapshot_at": s["snapshot_at"],
            "snapshot_ok": s["ok"],
        })

    # 4) Zapis do bazy dopiero po skompletowaniu wszystkich zapytań HTTP (A1)
    save_collected_match(parsed, details, match_stats, db)
    for r in roster:
        s = snaps[r.player_id]
        if s["profile"]:
            parsed_profile = replace(parse_player_profile(s["profile"], lifetime_stats=s["lifetime"]), stats_json=None)
            save_player_profile(parsed_profile, parse_friends(s["profile"]), db, fetched_at=s["snapshot_at"])
        if s["hist"]:
            save_history_context(parse_history_context(r.player_id, s["hist"]), db)
            save_history_rosters(parse_history_rosters(s["hist"]), db)
        if s["ok"] and s["lifetime"]:
            save_lifetime_snapshot(r.player_id, s["lifetime"], db, fetched_at=s["snapshot_at"], match_id=match_id)

    save_roster_snapshots(rows, db)

    # 5) stan śledzonych graczy z tego meczu: nowa migawka staje się punktem odniesienia
    for r in roster:
        if r.player_id not in tracked:
            continue
        s = snaps[r.player_id]
        if s["elo_after"] is None:
            continue
        db.execute_write(
            """
            UPDATE tracked_players
            SET last_elo = ?, last_elo_at = ?, last_matches = ?, level_band = COALESCE(?, level_band)
            WHERE player_id = ?
            """,
            (s["elo_after"], s["snapshot_at"], s["matches"], s["level"], r.player_id),
        )

    ok = sum(s["ok"] for s in snaps.values())
    teams_with_elo = sum(1 for side in ("faction1", "faction2")
                         if all(elo_before.get(r.player_id) is not None for r in roster if r.team == side))
    mark_queue(db, match_id, "DONE", f"migawki ważne {ok}/10, ELO przed: {teams_with_elo}/2 drużyny")
    return "DONE"


def process_queue(db: DBManager, min_delay: int, delay: float, limit: Optional[int] = None) -> Dict[str, int]:
    """Obsługuje kolejkę od najnowszego meczu (DESC), żeby nie tracić ważności świeżych migawek (B3)."""
    query = (
        "SELECT match_id, attempts FROM tracker_queue "
        "WHERE status = 'WAITING' AND finished_at <= ? "
        "ORDER BY finished_at DESC"
    )
    params: tuple = (now() - min_delay,)
    if limit is not None:
        query += " LIMIT ?"
        params = (now() - min_delay, limit)

    due = db.fetch_all(query, params)
    result: Dict[str, int] = {}
    for match_id, attempts in due:
        try:
            st = process_match(db, match_id, attempts, delay)
        except Exception as e:  # jeden zepsuty mecz nie może zatrzymać śledzenia
            logger.exception(f"Błąd przy meczu {match_id}: {e}")
            retry_or_fail(db, match_id, attempts, f"wyjątek: {e}")
            st = "ERROR"
        result[st] = result.get(st, 0) + 1
    return result


# ============================================================================
# KROK 4: HISTORIA 30 MECZÓW (w tym samym procesie)
# ============================================================================

def enrich_some(db: DBManager, n: int, delay: float) -> int:
    if n <= 0:
        return 0
    rows = get_pending_matches(db, limit=n)
    for match_id, started_at in rows:
        enrich_single_match(match_id, started_at, db, delay=delay)
    return len(rows)


# ============================================================================
# KROK 5: PĘTLA GŁÓWNA
# ============================================================================

def print_status(db: DBManager) -> None:
    counts = active_per_level(db)
    checked, dropped = db.fetch_one("SELECT COUNT(*), COALESCE(SUM(active = 0), 0) FROM tracked_players")
    q = dict(db.fetch_all("SELECT status, COUNT(*) FROM tracker_queue GROUP BY status"))
    m = db.fetch_one(
        """
        SELECT COUNT(DISTINCT mr.match_id),
               SUM(mr.snapshot_ok), COUNT(mr.player_id),
               SUM(mr.elo_before IS NOT NULL),
               SUM(mr.elo_before_exact IS NOT NULL AND mr.elo_before IS NOT NULL),
               AVG(ABS(mr.elo_before - mr.elo_before_exact)),
               MAX(ABS(mr.elo_before - mr.elo_before_exact))
        FROM match_rosters mr
        """
    )
    done_hist = db.fetch_one("SELECT COUNT(*) FROM collected_matches WHERE history_status = 'DONE'")[0]
    last_24h = db.fetch_one("SELECT COUNT(*) FROM collected_matches WHERE finished_at >= ?", (now() - 86400,))[0]
    rosters = db.fetch_one(
        """
        SELECT COUNT(DISTINCT hc.match_id),
               COUNT(DISTINCT CASE WHEN EXISTS (SELECT 1 FROM history_rosters hr WHERE hr.match_id = hc.match_id)
                                   THEN hc.match_id END)
        FROM match_rosters mr JOIN history_context hc ON hc.player_id = mr.player_id
        WHERE mr.match_id = (SELECT match_id FROM collected_matches ORDER BY finished_at DESC LIMIT 1)
        """
    )
    n, ok, rows, with_elo, checks, mae, maxerr = m
    logger.info(f"Śledzeni na poziomach 1-10: {list(counts.values())} (razem {sum(counts.values())}) | "
                f"sprawdzonych od początku: {checked}, w tym poza pulą: {dropped}")
    logger.info(f"Kolejka: {q}")
    if n:
        logger.info(
            f"Mecze: {n} (ostatnie 24 h: {last_24h}, z historią: {done_hist}) | ważne migawki: {ok}/{rows} | "
            f"ELO przed: {with_elo}/{rows} graczy | kontrola wzoru na {checks or 0} śledzonych: "
            f"średni błąd {mae if mae is not None else float('nan'):.1f}, maks. {maxerr} pkt ELO"
        )
        if rosters and rosters[0]:
            logger.info(f"Składy z historii (gracze ostatniego meczu): zapisane dla {rosters[1]}/{rosters[0]} meczów")


def run_tracker(per_level: int, poll_minutes: float, min_delay_minutes: float, inactive_hours: int,
                enrich_per_cycle: int, max_new_per_cycle: int, delay: float, idle_seconds: float,
                max_cycles: Optional[int] = None) -> None:
    global _seeds_todo
    db = DBManager()
    db.init_database()
    _seeds_todo = None          # seedy spoza tracked_players sprawdzamy od nowa przy każdym uruchomieniu
    _skip_this_run.clear()
    # mecze, którym nie udało się pobrać historii (np. chwilowy błąd API), dostają kolejną próbę po restarcie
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

                due = tracked_rows(db, "active = 1 AND (last_polled_at IS NULL OR last_polled_at <= ?)",
                                   (now() - poll_interval,))
                for tp in due:
                    try:
                        poll_player(db, tp, inactive_hours)
                    except Exception as e:  # jeden gracz nie może zatrzymać sprawdzania pozostałych
                        logger.exception(f"Błąd przy sprawdzaniu gracza {tp['nickname']}: {e}")
                    pause(delay)
                    # obsługujemy do QUEUE_BATCH_IN_POLL świeżych meczów między graczami (B3)
                    process_queue(db, min_delay, delay, limit=QUEUE_BATCH_IN_POLL)

                process_queue(db, min_delay, delay)
                enrich_some(db, enrich_per_cycle, delay)

                if now() - last_report >= 3600:
                    print_status(db)
                    last_report = now()
            except Exception as e:
                logger.exception(f"Błąd w cyklu śledzenia: {e}")

            cycle += 1
            if max_cycles is not None and cycle >= max_cycles:
                break
            pause(idle_seconds)
    except KeyboardInterrupt:
        logger.warning("Zatrzymano (Ctrl+C). Stan jest w bazie, po ponownym uruchomieniu śledzenie wraca.")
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

    run_tracker(args.per_level, args.poll_minutes, args.min_delay_minutes, args.inactive_hours,
                args.enrich_per_cycle, args.max_new_per_cycle, args.delay, args.idle_seconds)


if __name__ == "__main__":
    main()