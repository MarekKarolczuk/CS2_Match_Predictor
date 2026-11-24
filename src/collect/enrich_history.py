import argparse
import logging
import time
from typing import List, Optional, Tuple

from src.collect.faceit_api_client import get_player_match_stats
from src.db.db_manager import DBManager
from src.db.repository import save_player_history
from src.db.parsers import parse_player_history

logger = logging.getLogger(__name__)


def get_pending_matches(db: DBManager, limit: Optional[int] = None) -> List[Tuple[str, int]]:
    """Pobiera mecze-próbki oczekujące na pobranie historii (history_status = 'PENDING')."""
    query = """
        SELECT match_id, started_at
        FROM collected_matches
        WHERE history_status = 'PENDING'
        ORDER BY started_at ASC
    """
    params = ()
    if limit is not None and limit > 0:
        query += " LIMIT ?"
        params = (limit,)
    return db.fetch_all(query, params)


def get_match_roster_player_ids(match_id: str, db: DBManager) -> List[str]:
    """Zwraca identyfikatory graczy biorących udział w danym meczu."""
    rows = db.fetch_all(
        "SELECT player_id FROM match_rosters WHERE match_id = ?",
        (match_id,),
    )
    return [row[0] for row in rows]


def enrich_single_match(match_id: str,started_at: int,db: DBManager,matches_per_player: int = 30,delay: float = 0.05, ) -> int:
    """
    Pobiera historię meczów 5v5 sprzed rozpoczęcia badanego meczu dla każdego z 10 graczy.
    Jeśli pobranie danych dla któregokolwiek gracza nie powiedzie się, mecz oznacza jako FAILED.
    """
    player_ids = get_match_roster_player_ids(match_id, db)
    if len(player_ids) != 10:
        logger.warning(f"Mecz {match_id} ma niekompletny skład ({len(player_ids)}/10 graczy). Oznaczam jako FAILED.")
        db.execute_write(
            "UPDATE collected_matches SET history_status = 'FAILED' WHERE match_id = ?",
            (match_id,),
        )
        return 0

    to_timestamp_ms = started_at * 1000
    total_saved_for_match = 0
    has_failure = False

    for p_id in player_ids:
        raw_stats = get_player_match_stats(
            player_id=p_id,
            limit=matches_per_player,
            to_timestamp=to_timestamp_ms,
        )

        if raw_stats is None:
            logger.warning(f"Brak odpowiedzi API dla gracza {p_id} w meczu {match_id}.")
            has_failure = True
            break

        try:
            entries = parse_player_history(p_id, raw_stats)
            if entries:
                save_player_history(entries, db)
                total_saved_for_match += len(entries)
        except ValueError as e:
            logger.exception(f"Błąd walidacji danych gracza {p_id} w meczu {match_id}: {e}")
            has_failure = True
            break

        if delay > 0:
            time.sleep(delay)

    # FAILED, jeśli dla choć jednego gracza nie udało się pobrać historii (track.py przy starcie zmienia FAILED z powrotem na PENDING)
    new_status = "FAILED" if has_failure else "DONE"
    db.execute_write(
        "UPDATE collected_matches SET history_status = ? WHERE match_id = ?",
        (new_status, match_id),
    )

    return 0 if has_failure else total_saved_for_match


def run_enrichment(limit: Optional[int] = None, delay: float = 0.05, matches_per_player: int = 30,) -> None:
    """Główna pętla procesu wzbogacania historii meczów."""
    db = DBManager()
    queue = get_pending_matches(db, limit=limit)
    total = len(queue)

    if total == 0:
        logger.info("Brak meczów do przetworzenia w kolejce (history_status = 'PENDING').")
        return

    logger.info(f"Rozpoczęto wzbogacanie historii. Mecze w kolejce: {total} (max {matches_per_player} gier/gracz)")
    matches_done = 0
    total_history_rows = 0
    start_time = time.time()

    try:
        for idx, (match_id, started_at) in enumerate(queue, 1):
            saved = enrich_single_match(
                match_id=match_id,
                started_at=started_at,
                db=db,
                matches_per_player=matches_per_player,
                delay=delay,
            )
            if saved > 0:
                matches_done += 1
                total_history_rows += saved

            elapsed = time.time() - start_time
            logger.info(
                f"Przetworzono {idx}/{total} ({match_id[:8]}...). "
                f"Zapisano w meczu: +{saved} wierszy | Czas: {elapsed:.1f}s"
            )

    except KeyboardInterrupt:
        logger.warning("\nPrzerwano (Ctrl+C). Mecz przerwany w trakcie zostaje PENDING i wróci przy następnym uruchomieniu.")
    finally:
        total_time = (time.time() - start_time) / 60
        logger.info(
            f"Koniec sesji. Przetworzono {matches_done}/{total} meczów-próbek, "
            f"zapisano {total_history_rows} wierszy historii w {total_time:.2f} min."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Wzbogaca mecze-próbki o historię 5v5 zawodników sprzed meczu.")
    parser.add_argument("--limit", type=int, default=None, help="Maksymalna liczba meczów do przetworzenia.")
    parser.add_argument("--matches-per-player", type=int, default=30, help="Liczba ostatnich meczów do pobrania dla gracza (domyślnie 30).")
    parser.add_argument("--delay", type=float, default=0.05, help="Opóźnienie między zapytaniami w sekundach.")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    run_enrichment(limit=args.limit, delay=args.delay, matches_per_player=args.matches_per_player)


if __name__ == "__main__":
    main()