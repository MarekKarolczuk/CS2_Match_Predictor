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
        conn = sqlite3.connect(self.db_path)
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



