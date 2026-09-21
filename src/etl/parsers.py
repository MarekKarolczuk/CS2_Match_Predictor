import json
from dataclasses import dataclass


@dataclass(frozen=True)
class MatchRoster:
    match_id: str
    player_id: str
    nickname: str
    team: str
    skill_level: int | None
    membership: str | None
    is_leader: int


@dataclass(frozen=True)
class CollectedMatch:
    # Metadane meczu
    match_id: str
    game_mode: str
    competition_type: str | None
    region: str | None
    map: str
    started_at: int
    finished_at: int
    winner_team: str
    calculate_elo: int | None

    # Wyniki końcowe
    f1_score: int
    f2_score: int
    map_pick_team: str | None

    # Statystyki przedmeczowe - Frakcja 1
    f1_win_probability: float | None
    f1_rating: int | None
    f1_avg_skill_level: float | None
    f1_min_skill_level: int | None
    f1_max_skill_level: int | None
    f1_premade: int | None

    # Statystyki przedmeczowe - Frakcja 2
    f2_win_probability: float | None
    f2_rating: int | None
    f2_avg_skill_level: float | None
    f2_min_skill_level: int | None
    f2_max_skill_level: int | None
    f2_premade: int | None

    # Kopia surowego rekordu z API
    raw_json: str | None


def parse_roster(details: dict) -> list[MatchRoster]:
    """Ekstrahuje składy obu drużyn z obiektu szczegółów meczu."""
    match_id = details.get("match_id", "")
    roster_entries: list[MatchRoster] = []
    teams = details.get("teams", {})

    for team_name in ("faction1", "faction2"):
        team_data = teams.get(team_name, {})
        leader_id = team_data.get("leader")
        players = team_data.get("roster", [])

        for player in players:
            player_id = player.get("player_id")
            if not player_id:
                continue

            entry = MatchRoster(
                match_id=match_id,
                player_id=player_id,
                nickname=player.get("nickname", "unknown"),
                team=team_name,
                skill_level=player.get("game_skill_level"),
                membership=player.get("membership"),
                is_leader=1 if (player_id == leader_id) else 0,
            )
            roster_entries.append(entry)

    return roster_entries


def parse_match_details(details: dict, history_item: dict, match_stats: dict | None = None) -> CollectedMatch:

    """Parsuje dane meczu, wyliczając statystyki zespołowe i flagi premade."""

    match_id = details["match_id"]
    game_mode = history_item.get("game_mode") or "5v5"
    competition_type = details.get("competition_type")
    region = details.get("region")

    # Obsługa wyboru mapy z fallbackiem
    voting_pick = details.get("voting", {}).get("map", {}).get("pick", [])
    map_name = voting_pick[0] if voting_pick else "unknown"

    started_at = details["started_at"]
    finished_at = details["finished_at"]

    results = details.get("results", {})
    winner_team = results.get("winner", "unknown")
    score = results.get("score", {})
    f1_score = score.get("faction1", 0)
    f2_score = score.get("faction2", 0)

    raw_elo = details.get("calculate_elo")
    calculate_elo = int(raw_elo) if raw_elo is not None else None

    teams = details.get("teams", {})
    f1_team = teams.get("faction1", {})
    f2_team = teams.get("faction2", {})

    f1_stats = f1_team.get("stats", {})
    f2_stats = f2_team.get("stats", {})

    # Wyliczanie poziomów umiejętności z rostera, ponieważ API FACEIT może zwracać 0 dla niektórych graczy (np. gdy mają ukryte ELO)
    roster = parse_roster(details)

    # Odrzucamy zarówno brak wartości (None), jak i nieskalibrowane zera (0)
    # Dzięki temu unikamy zafałszowania średnich poziomów drużynowych, 
    # jedyny problem może wystąpić, gdy w druzynie znajdują się gracze z dużą różnicą poziomu umiejętności, a niektórzy z nich mają ukryte ELO 
    f1_skills = [
        p.skill_level for p in roster 
        if p.team == "faction1" and (p.skill_level is not None) and (p.skill_level > 0)
    ]
    f2_skills = [
        p.skill_level for p in roster 
        if p.team == "faction2" and (p.skill_level is not None) and (p.skill_level > 0)
    ]

    f1_avg = round(sum(f1_skills) / len(f1_skills), 2) if f1_skills else None
    f1_min = min(f1_skills) if f1_skills else None
    f1_max = max(f1_skills) if f1_skills else None

    f2_avg = round(sum(f2_skills) / len(f2_skills), 2) if f2_skills else None
    f2_min = min(f2_skills) if f2_skills else None
    f2_max = max(f2_skills) if f2_skills else None

    # Ekstrakcja statusu premade z endpointu stats
    f1_premade = None
    f2_premade = None
    if match_stats:
        rounds = match_stats.get("rounds", [])
        if rounds:
            f1_id = f1_team.get("faction_id")
            f2_id = f2_team.get("faction_id")
            for team in rounds[0].get("teams", []):
                t_id = team.get("team_id")
                is_premade = 1 if team.get("premade") else 0
                if t_id == f1_id:
                    f1_premade = is_premade
                elif t_id == f2_id:
                    f2_premade = is_premade

    return CollectedMatch(
        match_id=match_id,
        game_mode=game_mode,
        competition_type=competition_type,
        region=region,
        map=map_name,
        started_at=started_at,
        finished_at=finished_at,
        winner_team=winner_team,
        calculate_elo=calculate_elo,
        f1_score=f1_score,
        f2_score=f2_score,
        map_pick_team=None,
        f1_win_probability=f1_stats.get("winProbability"),
        f1_rating=f1_stats.get("rating"),
        f1_avg_skill_level=f1_avg,
        f1_min_skill_level=f1_min,
        f1_max_skill_level=f1_max,
        f1_premade=f1_premade,
        f2_win_probability=f2_stats.get("winProbability"),
        f2_rating=f2_stats.get("rating"),
        f2_avg_skill_level=f2_avg,
        f2_min_skill_level=f2_min,
        f2_max_skill_level=f2_max,
        f2_premade=f2_premade,
        raw_json=json.dumps(details),
    )