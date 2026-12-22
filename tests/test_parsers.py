"""Parsery na prawdziwych odpowiedziach API."""
import json
from pathlib import Path

from src.db.parsers import parse_match_details, parse_player_match_stats, parse_roster

DATA = Path(__file__).parent / "test_data"
DETAILS = json.loads((DATA / "5_match_details.json").read_text(encoding="utf-8"))
STATS = json.loads((DATA / "6_match_stats.json").read_text(encoding="utf-8"))


def test_match_stats_teams_match_roster():
    teams = {r.player_id: r.team for r in parse_roster(DETAILS)}
    stats = parse_player_match_stats(STATS, DETAILS)

    assert len(stats) == 10
    assert all(s.team == teams[s.player_id] for s in stats)


def test_match_details_winner_and_hidden_levels():
    """Ukryty poziom (0 z API) to None i nie wchodzi do średniej drużyny."""
    match = parse_match_details(DETAILS)
    levels = [r.skill_level for r in parse_roster(DETAILS) if r.team == "faction1"]

    assert match.winner_team in ("faction1", "faction2")
    assert None in levels
    assert match.f1_avg_skill_level == 8.75   # (8 + 10 + 7 + 10) / 4, a nie / 5
