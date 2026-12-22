"""
Zamraża bazę do pracy. Robi kopię bazy trackera do pliku FROZEN_DB_PATH (src/paths.py). Z tej kopii
powstaje zbiór, więc liczby w pracy się nie zmienią, kiedy tracker będzie zbierał dalej.
Z --to robi kopię do podanego pliku, np. kopię zapasową przed enrich.

URUCHOMIENIE (z głównego katalogu projektu, tracker zatrzymany):
  python -m src.db.freeze_db                                       # kopia do pracy
  python -m src.db.freeze_db --to data/kopia_przed_enrich.sqlite   # kopia zapasowa
"""
import argparse
from pathlib import Path

from src.db.db_manager import DBManager
from src.paths import DB_PATH, FROZEN_DB_PATH, short_path


def main() -> None:
    """Kopia bazy trackera i liczba meczów w kopii według stanu historii (do notatek)."""
    parser = argparse.ArgumentParser(description="Kopia bazy trackera do jednego pliku.")
    parser.add_argument("--to", type=Path, default=FROZEN_DB_PATH, help=f"plik kopii (domyślnie {short_path(FROZEN_DB_PATH)})")
    args = parser.parse_args()

    DBManager(DB_PATH).backup_to(args.to)
    con = DBManager(args.to).connect_read_only()
    by_status = dict(con.execute("SELECT history_status, COUNT(*) FROM collected_matches "
                                 "GROUP BY history_status ORDER BY history_status").fetchall())
    con.close()
    print(f"Zapisano {short_path(args.to)}: mecze {sum(by_status.values())}, według historii: "+ ", ".join(f"{status} {count}" for status, count in by_status.items()))


if __name__ == "__main__":
    main()
