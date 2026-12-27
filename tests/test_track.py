"""Zapis meczu w trackerze na prawdziwych odpowiedziach API, bez sieci i na pustej bazie."""
import json
from collections import Counter
from pathlib import Path

from src.collect import track
from src.db.db_manager import DBManager
from src.features.build_features import build_features_table

DATA = Path(__file__).parent / "test_data"
PLAYER = json.loads((DATA / "2_player_by_id.json").read_text(encoding="utf-8"))
LIFETIME = json.loads((DATA / "3_player_lifetime_stats.json").read_text(encoding="utf-8"))
HISTORY = json.loads((DATA / "4_player_history.json").read_text(encoding="utf-8"))
DETAILS = json.loads((DATA / "5_match_details.json").read_text(encoding="utf-8"))
STATS = json.loads((DATA / "6_match_stats.json").read_text(encoding="utf-8"))


def lifetime_after_match(player_id: str) -> dict:
    """Plik jest od jednego gracza, a seria wygranych musi pasować do wyniku meczu, bo inaczej migawka odpada z cech."""
    winners = [p["player_id"] for p in DETAILS["teams"][DETAILS["results"]["winner"]]["roster"]]
    streak = "1" if player_id in winners else "0"
    return dict(LIFETIME, lifetime=dict(LIFETIME["lifetime"], **{"Current Win Streak": streak}))


def test_process_match_saves_snapshots_for_features(monkeypatch, tmp_path):
    """Testuje zapis jednego meczu (migawki 10 graczy, a na końcu cechy policzone z tej samej bazy)."""
    # Arrange
    db = DBManager(tmp_path / "test.sqlite")
    db.init_database()
    after_match = DETAILS["finished_at"] + 600
    monkeypatch.setattr(track, "now", lambda: after_match)
    monkeypatch.setattr(track, "get_match_details", lambda match_id: DETAILS)
    monkeypatch.setattr(track, "get_match_stats", lambda match_id: STATS)
    monkeypatch.setattr(track, "get_player_by_player_id", lambda player_id: dict(PLAYER, player_id=player_id))
    monkeypatch.setattr(track, "get_player_lifetime_stats", lifetime_after_match)
    # historia zaczyna się od tego meczu, więc każda migawka jest ważna
    monkeypatch.setattr(track, "get_player_history", lambda player_id, limit: HISTORY)

    # Act
    status = track.process_match(db, DETAILS["match_id"], attempts=0, delay=0)
    snapshots = db.fetch_all("SELECT elo_after, snapshot_at, snapshot_ok FROM match_rosters")
    con = db.connect_read_only()
    lifetimes = Counter()
    df, _ = build_features_table(con, lifetime_status=lifetimes)
    con.close()

    # Assert
    assert status == "DONE"
    assert snapshots == [(1246, after_match, 1)] * 10       # ELO z profilu, czas migawki, snapshot_ok
    assert lifetimes == {"ok": 10}                          # u każdego gracza da się odjąć ten mecz od migawki
    assert df["rating_diff"].tolist() == [31]               # 1799 - 1768
    assert df["premade_pairs_diff"].tolist() == [1]         # w faction1 dwóch graczy grało razem też wcześniej
