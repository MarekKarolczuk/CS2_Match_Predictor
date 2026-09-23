from datetime import datetime
import json
from dataclasses import dataclass
from typing import Any

def _parse_iso_to_unix(date_str: str | None) -> int | None:
    """Konwertuje format ISO 8601 (np. '2020-03-31T17:45:26.664Z') na unix timestamp."""
    if not date_str:
        return None
    try:
        clean_date = date_str.replace("Z", "+00:00")
        return int(datetime.fromisoformat(clean_date).timestamp())
    except (ValueError, TypeError):
        return None

def _safe_int(val: Any, default: int | None = None) -> int | None:
    """Bezpiecznie rzutuje wartość na int. 
    Obsługuje stringi ('13', '13.0'), liczby oraz wartości None/błędne.
    """
    if val is None:
        return default
    try:
        if isinstance(val, str):
            val = val.replace("%", "").strip()
        return int(float(val))
    except (ValueError, TypeError):
        return default
    

def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None:
        return default
    try:
        if isinstance(val, str):
            val = val.replace("%", "").strip()
        return float(val)
    except (ValueError, TypeError):
        return default

# ------------------------------------------------
# klasy danych reprezentujące rekordy z API FACEIT
# ------------------------------------------------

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
    raw_stats_json: str | None = None

@dataclass(frozen=True)
class PlayerCache:
    player_id: str
    nickname: str
    country: str | None
    activated_at: int | None
    skill_level: int | None
    elo: int | None
    stats_json: str | None = None
    cs2_matches_count: int = 0
    all_matches_count: int = 0
    first_seen: int | None = None
    raw_json: str | None = None


@dataclass(frozen=True)
class PlayerMatchStats:
    # klucze i metadane
    player_id: str
    match_id: str
    skill_level: int | None  # Poziom FACEIT w momencie meczu

    # informacje o wyniku
    team: str  # Frakcja, w której grał gracz ('faction1' lub 'faction2')
    rounds: int | None  # Liczba rozegranych rund
    result: int  # 1 wygrana / 0 przegrana
    final_score: int | None = None  # Wynik końcowy drużyny gracza (np. 13)
    first_half_score: int | None = None
    second_half_score: int | None = None
    overtime_score: int | None = None
    score_diff: int | None = None  # Różnica rund (np. 13-10 = 3)

    # podstawowe
    kills: int | None = None
    deaths: int | None = None
    assists: int | None = None
    mvps: int | None = None
    headshots: int | None = None
    headshots_pct: float | None = None  # "Headshots %"
    kd_ratio: float | None = None  # "K/D Ratio"
    kr_ratio: float | None = None  # "K/R Ratio"
    adr: float | None = None
    damage: float | None = None

    # multikille
    double_kills: int | None = None
    triple_kills: int | None = None
    quadro_kills: int | None = None
    penta_kills: int | None = None

    # otwarcia / entry
    entry_count: int | None = None
    entry_wins: int | None = None
    first_kills: int | None = None
    match_entry_rate: float | None = None
    match_entry_success_rate: float | None = None

    # clutche
    clutch_kills: int | None = None
    c1v1_count: int | None = None
    c1v1_wins: int | None = None
    match_1v1_win_rate: float | None = None
    c1v2_count: int | None = None
    c1v2_wins: int | None = None
    match_1v2_win_rate: float | None = None

    # utility / flash
    utility_count: int | None = None
    utility_successes: int | None = None
    utility_enemies: int | None = None
    utility_damage: float | None = None
    utility_usage_per_round: float | None = None
    utility_damage_per_round: float | None = None  # "Utility Damage per Round in a Match"
    utility_success_rate: float | None = None  # "Utility Success Rate per Match"
    utility_damage_success_rate: float | None = None  # "Utility Damage Success Rate per Match"

    flash_count: int | None = None
    flash_successes: int | None = None
    flash_success_rate: float | None = None  # "Flash Success Rate per Match"
    enemies_flashed: int | None = None
    flashes_per_round: float | None = None  # "Flashes per Round in a Match"
    enemies_flashed_per_round: float | None = None  # "Enemies Flashed per Round in a Match"

    # broń specjalna
    sniper_kills: int | None = None
    sniper_kill_rate_per_round: float | None = None
    sniper_kill_rate_per_match: float | None = None
    pistol_kills: int | None = None
    knife_kills: int | None = None
    zeus_kills: int | None = None

    # polisa ubezpieczeniowa: pełny surowy JSON z API
    raw_stats_json: str | None = None
# ----------------------------------
# funkcje parsujące dane z API FACEIT
# ----------------------------------

def parse_roster(details: dict) -> list[MatchRoster]:
    """Parsuje skład meczu."""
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


def parse_match_details(details: dict,history_item: dict | None = None,match_stats: dict | None = None) -> CollectedMatch:

    """Parsuje dane meczu, wyliczając statystyki zespołowe i flagi premade."""

    match_id = details.get("match_id")
    # pobranie trybu: najpierw z history_item, potem ze stats, na końcu domyślne 5v5
    game_mode = "5v5"
    if history_item and history_item.get("game_mode"):
        game_mode = history_item["game_mode"]
    elif match_stats and match_stats.get("rounds"):
        game_mode = match_stats["rounds"][0].get("game_mode", "5v5")

    competition_type = details.get("competition_type")
    region = details.get("region")

    # Obsługa wyboru mapy z fallbackiem
    voting_pick = details.get("voting", {}).get("map", {}).get("pick", [])
    map_name = voting_pick[0] if voting_pick else "unknown"

    started_at = details["started_at"]
    finished_at = details["finished_at"]

    results = details.get("results", {})
    winner_team = results.get("winner")
    if winner_team not in ("faction1", "faction2"):
        raise ValueError(f"Mecz {match_id} ma nieprawidłowego zwycięzcę: {winner_team}")

    score = results.get("score")
    if not score or "faction1" not in score or "faction2" not in score:
        raise ValueError(f"Mecz {match_id} nie posiada kompletnej punktacji w results.score")

    f1_score = int(score["faction1"])
    f2_score = int(score["faction2"])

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
        raw_stats_json=json.dumps(match_stats) if match_stats else None,  
    )
    


def parse_player_profile(player_data: dict,lifetime_stats: dict | None = None,first_seen: int | None = None) -> PlayerCache:
    
    """
    Parser dla tabeli players_cache.
    """
    player_id = player_data.get("player_id")
    if not player_id:
        raise ValueError("Dane gracza nie zawierają wymaganego klucza player_id")
    nickname = player_data.get("nickname", "unknown")
    country = player_data.get("country")
    activated_at = _parse_iso_to_unix(player_data.get("activated_at"))

    # Statystyki zagnieżdżone dla CS2
    cs2_games = player_data.get("games", {}).get("cs2", {})
    skill_level = cs2_games.get("skill_level")
    elo = cs2_games.get("faceit_elo")

    # Wyciąganie ilosci rozegranych meczów 
    lifetime = lifetime_stats.get("lifetime", {}) if lifetime_stats else {}

    cs2_matches_count = _safe_int(lifetime.get("Total Matches"), default=0)
    all_matches_count = _safe_int(lifetime.get("Matches"), default=0)

    return PlayerCache(
        player_id=player_id,
        nickname=nickname,
        country=country,
        activated_at=activated_at,
        skill_level=skill_level,
        elo=elo,
        cs2_matches_count=cs2_matches_count,
        all_matches_count=all_matches_count,
        stats_json=json.dumps(lifetime_stats) if lifetime_stats else None,
        raw_json=json.dumps(player_data),
        first_seen=first_seen,
    )

def parse_player_match_stats(match_stats: dict,details: dict | None = None) -> list[PlayerMatchStats]:
    """
    Parser dla tabeli player_match_stats.
    """

    rounds = match_stats.get("rounds", [])
    if not rounds:
        return []

    round_data = rounds[0]
    match_id = round_data.get("match_id", "")
    round_stats = round_data.get("round_stats", {})
    total_rounds = _safe_int(round_stats.get("Rounds"))

    # Mapowanie team_id -> 'faction1'/'faction2' oraz player_id -> skill_level 
    # endpoint get_match_stats() nie zawiera ktora druzyna to faction1/faction2, ani skill_level graczy, dlatego musimy to wyciągnąć z  get_match_details()
    team_mapping: dict[str, str] = {}  # np. key: 5ec92bc0-6580-4d64-9a73-6eb12a7260cf  value: faction1
    skill_mapping: dict[str, int | None] = {} # np. key 5ec92bc0-6580-4d64-9a73-6eb12a7260cf  value: 10 (level który można osiągnąć powyżej 2000 elo)
    if details:
        teams = details.get("teams", {})
        f1_id = teams.get("faction1", {}).get("faction_id")
        f2_id = teams.get("faction2", {}).get("faction_id")
        if f1_id:
            team_mapping[f1_id] = "faction1"
        if f2_id:
           team_mapping[f2_id] = "faction2"

        # Pętla, która służy do zdobycia game_skill_level(oparte na wartości elo) dla każdego gracza przypisanego do danej drużyny
        for faction_name in ("faction1", "faction2"):
            for player in teams.get(faction_name, {}).get("roster", []): 
                p_id = player.get("player_id")
                if p_id:
                    skill_mapping[p_id] = player.get("game_skill_level")

    teams_data = round_data.get("teams", [])


    # Pobieramy punkty obu drużyn: element 0 to drużyna 1, element 1 to drużyna 2
    scores: list[int | None] = [
        _safe_int(teams_data[0].get("team_stats", {}).get("Final Score")) if len(teams_data) > 0 else None,
        _safe_int(teams_data[1].get("team_stats", {}).get("Final Score")) if len(teams_data) > 1 else None,
    ]

    parsed_players: list[PlayerMatchStats] = []

    for idx, team_entry in enumerate(teams_data):
        raw_team_id = team_entry.get("team_id")
        
        # Fallback frakcji (jeśli brak obiektu details, mapujemy po indeksie 0 -> faction1, 1 -> faction2)
        fallback_faction = "faction1" if idx == 0 else "faction2"
        faction_name = team_mapping.get(raw_team_id, fallback_faction)

        team_stats = team_entry.get("team_stats", {})
        team_win = 1 if team_stats.get("Team Win") == "1" else 0
        final_score = _safe_int(team_stats.get("Final Score"))

        
        # Wynik przeciwnika: jeśli jesteśmy na drużynie 0, rywal to 1. Jeśli na 1, rywal to 0.
        opp_idx = 1 if idx == 0 else 0
        opp_score = scores[opp_idx]
        # Różnica rund: wynik własny minus wynik rywala (np. 13 - 10 = +3)
        score_diff = None
        if final_score is not None and opp_score is not None:
            score_diff = final_score - opp_score

        for player_entry in team_entry.get("players", []):
            player_id = player_entry.get("player_id", "")
            if not player_id:
                continue
            ps = player_entry.get("player_stats", {})

            stats_record = PlayerMatchStats(
                # klucze i metadane
                player_id=player_id,
                match_id=match_id,
                skill_level=skill_mapping.get(player_id),

                # informacje o wyniku
                team=faction_name,
                rounds=total_rounds,
                result=team_win,
                final_score=final_score,
                first_half_score=_safe_int(team_stats.get("First Half Score")),
                second_half_score=_safe_int(team_stats.get("Second Half Score")),
                overtime_score=_safe_int(team_stats.get("Overtime score")),
                score_diff=score_diff,

                # podstawowe
                kills=_safe_int(ps.get("Kills")),
                deaths=_safe_int(ps.get("Deaths")),
                assists=_safe_int(ps.get("Assists")),
                mvps=_safe_int(ps.get("MVPs")),
                headshots=_safe_int(ps.get("Headshots")),
                headshots_pct=_safe_float(ps.get("Headshots %")),
                kd_ratio=_safe_float(ps.get("K/D Ratio")),
                kr_ratio=_safe_float(ps.get("K/R Ratio")),
                adr=_safe_float(ps.get("ADR")),
                damage=_safe_float(ps.get("Damage")),

                # multikille
                double_kills=_safe_int(ps.get("Double Kills")),
                triple_kills=_safe_int(ps.get("Triple Kills")),
                quadro_kills=_safe_int(ps.get("Quadro Kills")),
                penta_kills=_safe_int(ps.get("Penta Kills")),

                # otwarcia / entry
                entry_count=_safe_int(ps.get("Entry Count")),
                entry_wins=_safe_int(ps.get("Entry Wins")),
                first_kills=_safe_int(ps.get("First Kills")),
                match_entry_rate=_safe_float(ps.get("Match Entry Rate")),
                match_entry_success_rate=_safe_float(ps.get("Match Entry Success Rate")),

                # clutche
                clutch_kills=_safe_int(ps.get("Clutch Kills")),
                c1v1_count=_safe_int(ps.get("1v1 Count")),
                c1v1_wins=_safe_int(ps.get("1v1 Wins")),
                match_1v1_win_rate=_safe_float(ps.get("Match 1v1 Win Rate")),
                c1v2_count=_safe_int(ps.get("1v2 Count")),
                c1v2_wins=_safe_int(ps.get("1v2 Wins")),
                match_1v2_win_rate=_safe_float(ps.get("Match 1v2 Win Rate")),

                # utility / flash
                utility_count=_safe_int(ps.get("Utility Count")),
                utility_successes=_safe_int(ps.get("Utility Successes")),
                utility_enemies=_safe_int(ps.get("Utility Enemies")),
                utility_damage=_safe_float(ps.get("Utility Damage")),
                utility_usage_per_round=_safe_float(ps.get("Utility Usage per Round")),
                utility_damage_per_round=_safe_float(ps.get("Utility Damage per Round in a Match")),
                utility_success_rate=_safe_float(ps.get("Utility Success Rate per Match")),
                utility_damage_success_rate=_safe_float(ps.get("Utility Damage Success Rate per Match")),

                flash_count=_safe_int(ps.get("Flash Count")),
                flash_successes=_safe_int(ps.get("Flash Successes")),
                flash_success_rate=_safe_float(ps.get("Flash Success Rate per Match")),
                enemies_flashed=_safe_int(ps.get("Enemies Flashed")),
                flashes_per_round=_safe_float(ps.get("Flashes per Round in a Match")),
                enemies_flashed_per_round=_safe_float(ps.get("Enemies Flashed per Round in a Match")),

                # broń specjalna
                sniper_kills=_safe_int(ps.get("Sniper Kills")),
                sniper_kill_rate_per_round=_safe_float(ps.get("Sniper Kill Rate per Round")),
                sniper_kill_rate_per_match=_safe_float(ps.get("Sniper Kill Rate per Match")),
                pistol_kills=_safe_int(ps.get("Pistol Kills")),
                knife_kills=_safe_int(ps.get("Knife Kills")),
                zeus_kills=_safe_int(ps.get("Zeus Kills")),

                # polisa ubezpieczeniowa
                raw_stats_json=json.dumps(player_entry)
            )
            parsed_players.append(stats_record)

    return parsed_players