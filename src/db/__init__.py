# Moduł bazy danych (src/db) — odpowiada za strukturę SQLite, parsowanie JSON-ów z API i zapis do tabel.
#
# Przepływ danych przez pliki w tym folderze:
#   Surowy JSON z API  -->  parsers.py (zamiana na obiekty @dataclass)  -->  repository.py (zapis SQL)  -->  db_manager.py  -->  plik bazy SQLite
#
# Opis plików:
# 1. schema.sql     - definicja 10 tabel z podziałem na Strefę 1 (aktualny stan graczy) i Strefę 2 (historia i migawki pod ML bez wycieku danych).
# 2. db_manager.py  - niskopoziomowe połączenie z SQLite: transakcje (with db.transaction()), włączanie kluczy obcych (PRAGMA foreign_keys) i trybu WAL.
# 3. init_db.py     - skrypt pomocniczy odpalany raz na start: czyta schema.sql i tworzy pusty plik bazy danych.
# 4. parsers.py     - wyciąga potrzebne pola z surowych JSON-ów z API FACEIT, czyści typy danych (np. poziom 0 -> None) i pakuje je w obiekty @dataclass.
# 5. repository.py  - gotowe funkcje zapisu (save_*) używane przez track.py i enrich_history.py. Bierze obiekty z parsers.py i wrzuca je do bazy przez db_manager.py.