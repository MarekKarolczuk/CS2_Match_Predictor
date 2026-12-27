"""Zapis profilu gracza na tymczasowej bazie."""
import json
from pathlib import Path

import pytest

from src.db.db_manager import DBManager
from src.db.parsers import parse_player_profile
from src.db.repository import save_player_profile

PLAYER = json.loads((Path(__file__).parent / "test_data" / "2_player_by_id.json").read_text(encoding="utf-8"))


def test_second_profile_save_keeps_tracked_player_and_first_seen(tmp_path):
    """REPLACE skasowałby wiersz w tracked_players (ON DELETE CASCADE) i nadpisał first_seen."""
    db = DBManager(tmp_path / "test.sqlite")
    db.init_database()
    profile = parse_player_profile(PLAYER)
    save_player_profile(profile, [], db)
    db.execute_write("INSERT INTO tracked_players (player_id, nickname) VALUES (?, ?)", (profile.player_id, profile.nickname))
    db.execute_write("UPDATE players_cache SET first_seen = 1 WHERE player_id = ?", (profile.player_id,))

    save_player_profile(profile, [], db)

    assert db.fetch_one("SELECT COUNT(*) FROM tracked_players") == (1,)
    assert db.fetch_one("SELECT first_seen FROM players_cache") == (1,)


def test_error_in_transaction_leaves_nothing_saved(tmp_path):
    """Błąd w środku transakcji cofa też zapis, który wcześniej się udał."""
    db = DBManager(tmp_path / "test.sqlite")
    db.init_database()

    with pytest.raises(ValueError, match="błąd po zapisie"):
        with db.transaction() as cur:
            cur.execute("INSERT INTO players_cache (player_id, nickname) VALUES ('p1', 'gracz')")
            raise ValueError("błąd po zapisie")

    assert db.fetch_one("SELECT COUNT(*) FROM players_cache") == (0,)
