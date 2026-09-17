import pytest
import sqlite3
import json
from src.db.db_manager import DBManager

# Inicjalizacja bazy testowej w folderze tests/
db = DBManager("tests/test_database.sqlite")
db.init_database()

def test_insert_and_fetch_player():
    """Testuje poprawne wstawianie i pobieranie danych gracza."""
    # Arrange
    db.execute_write("DELETE FROM players_cache")
    query = "INSERT INTO players_cache (player_id, nickname) VALUES (?, ?)"
    players_to_insert = [("id_1927", "Marazo"), ("id_2137", "Rocceroo")]

    # Act
    db.execute_write_many(query, players_to_insert)
    result_one = db.fetch_one("SELECT * FROM players_cache WHERE player_id = ?", ("id_1927",))
    result_all = db.fetch_all("SELECT * FROM players_cache")

    # Assert
    assert result_one[1] == "Marazo"
    assert len(result_all) == 2


def test_insert_player_with_json_stats():
    """Testuje wstawianie i odczytywanie zagnieżdżonych struktur JSON w kolumnie stats_json."""
    # Arrange
    db.execute_write("DELETE FROM players_cache")  
    player_stats = {"kills": 100, "deaths": 20}
    query = "INSERT INTO players_cache (player_id, nickname, stats_json) VALUES (?, ?, ?)"
    
    # Act
    db.execute_write(query, ("id_111", "s1mple", json.dumps(player_stats)))
    result = db.fetch_one("SELECT stats_json FROM players_cache WHERE player_id = ?", ("id_111",))

    # Assert
    assert json.loads(result[0]) == player_stats


def test_foreign_key_blocks_invalid_player():
    """Testuje, czy pragma foreign_keys=ON poprawnie blokuje naruszenia relacji między tabelami."""
    # Arrange
    db.execute_write("DELETE FROM tracked_players")  
    db.execute_write("DELETE FROM players_cache")  
    query = "INSERT INTO tracked_players (player_id, nickname) VALUES (?, ?)"
    
    # Act & Assert
    with pytest.raises(sqlite3.IntegrityError):
        # Próba wstawienia gracza do tracked_players bez jego obecności w players_cache
        db.execute_write(query, ("id_777", "donk666"))