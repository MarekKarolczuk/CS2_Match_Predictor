# zarzadzanie bazą danych SQLite w Pythonie z wykorzystaniem Context Managera do bezpiecznego wykonywania transakcji
# oraz inicjatyzacja bazy danych na podstawie pliku SQL
import sqlite3
import os 
from contextlib import contextmanager

class DBManager:
    """
    Główna klasa zarządzająca połączeniem z bazą danych SQLite.
    Odpowiada za inicjalizację tabel oraz bezpieczne wykonywanie transakcji.
    """
    def __init__(self, db_path: str = "data/cs2_database.sqlite") -> None:
        self.db_path = db_path

    @contextmanager
    def transaction(self):
        """
        Context Manager (tunel) do bezpiecznego łączenia z bazą.
        Automatycznie otwiera połączenie, włącza klucze obce, 
        a po wykonaniu zapytań robi commit lub rollback w przypadku błędu.
        """
        # timeout=5: czeka do 5s, gdy inny skrypt (np. enrich_history) akurat pisze do bazy
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.execute("PRAGMA foreign_keys = ON;")
        cursor = conn.cursor()
        
        try:
            yield cursor
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            cursor.close()
            conn.close()

    def init_database(self, schema_path: str = "src/db/schema.sql") -> None:
        """
        Tworzy strukturę bazy danych na podstawie pliku SQL.
        """
        # Sprawdzenie, czy plik schematu istnieje
        if not os.path.exists(schema_path):
            raise FileNotFoundError(f"Nie znaleziono pliku schematu: {schema_path}")
        
        # Bezpieczne odczytanie pliku tekstowego do zmiennej
        with open(schema_path, 'r', encoding='utf-8') as file:
            sql_script = file.read()

        #  Wykorzystanie Context Managera
        with self.transaction() as cursor:
            # Wysłanie tekstu z pliku do bazy
            cursor.executescript(sql_script)

        # tryb WAL pozwala jednemu skryptowi czytać z bazy, gdy drugi do niej pisze.
        # musi być w osobnym connect(), bo wewnątrz self.transaction() SQLite go nie włączy
        conn = sqlite3.connect(self.db_path, timeout=5)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
        finally:
            conn.close()


    def execute_write(self, query: str, params: tuple = ()) -> None:
        """
        Służy do wykonywania zapytań za pomocą metedy trasaction
        np. "INSERT INTO players (player_id, nickname) VALUES (?, ?)"
        gdzie query to zapytanie a Values to params
        """

        with self.transaction() as cursor:
            cursor.execute(query, params)


    def execute_write_many(self, query: str, params_list: list) -> None:
        """
        Służy do masowego wykonywania zapytań modyfikujących (np. wstawienie 10 graczy naraz).
        Szybsze niż wielokrotne użycie execute_write.
        """
        with self.transaction() as cursor:
            cursor.executemany(query, params_list)

    def fetch_one(self, query: str, params: tuple = ()) -> tuple | None:
        """
        Pobiera pojedynczy rekord z bazy danych (np. profil jednego gracza).
        Zwraca krotkę z danymi lub None, jeśli zapytanie nie zwróciło wyników.
        """
        with self.transaction() as cursor:
            cursor.execute(query, params)
            return cursor.fetchone()

    def fetch_all(self, query: str, params: tuple = ()) -> list:
        """
        Pobiera wszystkie pasujące rekordy z bazy danych (np. listę wszystkich meczów).
        Zwraca listę krotek. Jeśli nic nie znajdzie, zwraca pustą listę [].
        """
        with self.transaction() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()           