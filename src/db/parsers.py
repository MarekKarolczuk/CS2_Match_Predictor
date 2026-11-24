from datetime import datetime
import json
from dataclasses import dataclass
from typing import Any, Dict, List

# ------------------------------------------------
# Funkcje pomocnicze 
# ------------------------------------------------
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
    """Bezpiecznie rzutuje wartość na float.
    Obsługuje stringi ('13.5', '45%'), liczby oraz wartości None/błędne.
    """
    if val is None:
        return default
    try:
        if isinstance(val, str):
            val = val.replace("%", "").strip()
        return float(val)
    except (ValueError, TypeError):
        return default

def _level(val: Any) -> int | None:
    """Poziom FACEIT 1-10. Poziom 0 oznacza ukryte ELO, więc zwraca None."""
    lvl = _safe_int(val)
    return lvl if lvl is not None and 1 <= lvl <= 10 else None

def _elo(val: Any) -> int | None:
    """ELO FACEIT. Gracz w kalibracji ma w profilu ELO 0 (prawdziwego ELO jeszcze nie ma), więc zwraca None."""
    elo = _safe_int(val)
    return elo if elo is not None and elo > 0 else None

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

    # Statystyki przedmeczowe - Frakcja 1
    f1_win_probability: float | None
    f1_rating: int | None
    f1_avg_skill_level: float | None
    f1_min_skill_level: int | None
    f1_max_skill_level: int | None

    # Statystyki przedmeczowe - Frakcja 2
    f2_win_probability: float | None
    f2_rating: int | None
    f2_avg_skill_level: float | None
    f2_min_skill_level: int | None
    f2_max_skill_level: int | None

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

    # Kopia surowego rekordu z API (umożliwia re-parsowanie bez ponownego odpytywania API)
    raw_stats_json: str | None = None


@dataclass(frozen=True)
class PlayerHistoryEntry:
    player_id: str
    match_id: str
    map: str | None
    rounds: int | None
    result: int | None
    kills: int | None
    deaths: int | None
    assists: int | None
    kd_ratio: float | None
    kr_ratio: float | None
    adr: float | None
    headshots_pct: float | None
    mvps: int | None
    finished_at: int
    final_score: int | None = None     
    damage: int | None = None
    headshots: int | None = None
    double_kills: int | None = None
    triple_kills: int | None = None
    quadro_kills: int | None = None
    penta_kills: int | None = None
    competition_id: str | None = None


@dataclass(frozen=True)
class HistoryContext:
    """Kontekst meczu z historii, poziomy z chwili tamtego meczu."""
    player_id: str
    match_id: str
    finished_at: int
    skill_level: int | None        # poziom gracza w tamtym meczu
    team_avg_level: float | None   # średni poziom jego drużyny (bez poziomów 0)
    opp_avg_level: float | None    # średni poziom przeciwników (siła rywali)
    competition_id: str | None


@dataclass(frozen=True)
class HistoryRoster:
    """jeden gracz w jednym meczu z historii"""
    match_id: str
    player_id: str
    team: str                      # faction1 / faction2
    skill_level: int | None        # poziom z chwili tamtego meczu (0 z API -> None)
    won: int | None                # 1 = jego drużyna wygrała, None = API nie podało zwycięzcy
    finished_at: int

# ----------------------------------
# funkcje parsujące dane z API FACEIT
# ----------------------------------

def parse_roster(details: dict) -> list[MatchRoster]:
    """
    Parsuje skład obu drużyn z odpowiedzi get_match_details(match_id). Zwraca jeden MatchRoster na gracza. Gracze bez player_id są pomijani.
    """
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
                skill_level=_level(player.get("game_skill_level")),   # 0 z API to None
                membership=player.get("membership"),
                is_leader=1 if (player_id == leader_id) else 0,
            )
            roster_entries.append(entry)

    return roster_entries


def parse_match_details(details: dict,history_item: dict | None = None,match_stats: dict | None = None) -> CollectedMatch:

    """
    Parsuje dane meczu, wyliczając ogólne statystyki zespołowe dla każdej drużyny f1 oraz f2 (poziomy bez zer).

    details:      odpowiedź get_match_details(match_id) -> (wynik, mapa, składy, statystyki przedmeczowe drużyn: winProbability, rating).
    history_item: odpowiedź get_player_history(player_id) -> (game_mode, wynik, czas meczu). Używana do odczytu game_mode (jeśli dostępna).
    match_stats:  odpowiedź get_match_stats(match_id) -> (statystyki graczy i rund). Używana jako zapasowe źródło game_mode oraz zapisywana w raw_stats_json.
    """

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

    # Pominięcie wartości None zapobiega zaniżaniu średnich poziomów drużynowych.
    # Odchylenie średniej może wystąpić jedynie wtedy, gdy w drużynie o dużej rozpiętości umiejętności część graczy ma ukryte ELO. 
    f1_skills = [
        p.skill_level for p in roster 
        if p.team == "faction1" and p.skill_level is not None
    ]
    f2_skills = [
        p.skill_level for p in roster 
        if p.team == "faction2" and p.skill_level is not None
    ]

    f1_avg = round(sum(f1_skills) / len(f1_skills), 2) if f1_skills else None
    f1_min = min(f1_skills) if f1_skills else None
    f1_max = max(f1_skills) if f1_skills else None

    f2_avg = round(sum(f2_skills) / len(f2_skills), 2) if f2_skills else None
    f2_min = min(f2_skills) if f2_skills else None
    f2_max = max(f2_skills) if f2_skills else None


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
        f1_win_probability=f1_stats.get("winProbability"),
        f1_rating=f1_stats.get("rating"),
        f1_avg_skill_level=f1_avg,
        f1_min_skill_level=f1_min,
        f1_max_skill_level=f1_max,
        f2_win_probability=f2_stats.get("winProbability"),
        f2_rating=f2_stats.get("rating"),
        f2_avg_skill_level=f2_avg,
        f2_min_skill_level=f2_min,
        f2_max_skill_level=f2_max,
        raw_json=json.dumps(details),
        raw_stats_json=json.dumps(match_stats) if match_stats else None,  
    )


def parse_player_profile(player_data: dict,lifetime_stats: dict | None = None,first_seen: int | None = None) -> PlayerCache:
    
    """
    Parsuje profil gracza dla tabeli player_cache. Zwraca PlayerCache z danymi gracza, w tym poziomem i ELO dla CS2.

    player_data:    odpowiedź get_player_by_player_id(player_id: str) -> (nickname, country, activated_at, cs2_stats).
    lifetime_stats: odpowiedź get_player_lifetime_stats(player_id: str) -> (ilość meczów, stats_json), opcjonalna.
    first_seen:     czas pierwszego wykrycia gracza.

    Rzuca ValueError, gdy brak player_id. Pozostałe brakujące pola dostają wartości domyślne.
    """
    player_id = player_data.get("player_id")
    if not player_id:
        raise ValueError("Dane gracza nie zawierają wymaganego klucza player_id")
    nickname = player_data.get("nickname", "unknown")
    country = player_data.get("country")
    activated_at = _parse_iso_to_unix(player_data.get("activated_at"))

    # Statystyki zagnieżdżone dla CS2
    cs2_games = player_data.get("games", {}).get("cs2", {})
    skill_level = _level(cs2_games.get("skill_level"))
    elo = _elo(cs2_games.get("faceit_elo"))  # 0 w kalibracji -> None, żeby AVG() w SQL nie liczył zera jak prawdziwego ELO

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
    Parser dla tabeli player_match_stats. Zwraca listę statystyk meczowych dla wszystkich graczy z danego spotkania.

    match_stats: odpowiedź get_match_stats(match_id: str) -> (match_id, liczba rund, wyniki drużyn, szczegółowe statystyki graczy w danym meczu).
    details:     odpowiedź get_match_details(match_id: str) -> (faction_id drużyn, skład z game_skill_level).
    """

    rounds = match_stats.get("rounds", [])
    if not rounds:
        return []

    round_data = rounds[0]
    match_id = round_data.get("match_id", "")
    round_stats = round_data.get("round_stats", {})
    total_rounds = _safe_int(round_stats.get("Rounds"))

    # Mapowanie team_id -> 'faction1'/'faction2' oraz player_id -> skill_level.
    # Endpoint get_match_stats() nie określa, która drużyna to faction1/faction2, ani nie zawiera poziomów graczy dane te pochodzą z get_match_details().
    team_mapping: dict[str, str] = {}  # np. key: 5ec92bc0-6580-4d64-9a73-6eb12a7260cf -> value: 'faction1'
    skill_mapping: dict[str, int | None] = {}  # np. key: player_id -> value: 10 (poziom 1-10)
    if details:
        teams = details.get("teams", {})
        f1_id = teams.get("faction1", {}).get("faction_id")
        f2_id = teams.get("faction2", {}).get("faction_id")
        if f1_id:
            team_mapping[f1_id] = "faction1"
        if f2_id:
            team_mapping[f2_id] = "faction2"

        # Pobranie game_skill_level dla każdego gracza ze składu
        for faction_name in ("faction1", "faction2"):
            for player in teams.get(faction_name, {}).get("roster", []): 
                p_id = player.get("player_id")
                if p_id:
                    skill_mapping[p_id] = _level(player.get("game_skill_level"))   # 0 -> None

    teams_data = round_data.get("teams", [])

    # Wyniki rundowe obu drużyn według pozycji na liście teams_data (indeks 0 oraz indeks 1).
    # Kolejność na liście nie musi odpowiadać faction1/faction2 tablica służy wyłącznie do wyliczenia różnicy rund (score_diff).
    scores: list[int | None] = [
        _safe_int(teams_data[0].get("team_stats", {}).get("Final Score")) if len(teams_data) > 0 else None,
        _safe_int(teams_data[1].get("team_stats", {}).get("Final Score")) if len(teams_data) > 1 else None,
    ]

    parsed_players: list[PlayerMatchStats] = []

    for idx, team_entry in enumerate(teams_data):
        raw_team_id = team_entry.get("team_id")
        
        # Przypisanie frakcji po identyfikatorze team_id (z fallbackiem po indeksie, gdy brak obiektu details)
        fallback_faction = "faction1" if idx == 0 else "faction2"
        faction_name = team_mapping.get(raw_team_id, fallback_faction)

        team_stats = team_entry.get("team_stats", {})
        team_win = 1 if team_stats.get("Team Win") == "1" else 0
        final_score = _safe_int(team_stats.get("Final Score"))

        # Wynik drużyny przeciwnej z drugiego indeksu tablicy scores
        opp_idx = 1 if idx == 0 else 0
        opp_score = scores[opp_idx]
        # Różnica rund: wynik własnej drużyny minus wynik rywala (np. 13 - 10 = +3)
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
                # klucze clutchy w API są bez spacji: "1v1Count", "1v1Wins", "1v2Count", "1v2Wins"
                c1v1_count=_safe_int(ps.get("1v1Count")),
                c1v1_wins=_safe_int(ps.get("1v1Wins")),
                match_1v1_win_rate=_safe_float(ps.get("Match 1v1 Win Rate")),
                c1v2_count=_safe_int(ps.get("1v2Count")),
                c1v2_wins=_safe_int(ps.get("1v2Wins")),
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

def parse_friends(player_data: Dict[str, Any]) -> List[str]:
    """Wyciąga listę identyfikatorów znajomych (friends_ids) z profilu gracza."""
    friends = player_data.get("friends_ids")
    if not isinstance(friends, list):
        return []
    return [str(f_id) for f_id in friends if f_id]


def parse_player_history(player_id: str, history_response: Dict[str, Any]) -> List[PlayerHistoryEntry]:
    """
    Parsuje listę historycznych meczów gracza na wpisy tabeli player_history. Odrzuca rekordy niekompletne oraz mecze w trybach innych niż '5v5' (np. 2v2).

    player_id:        id gracza, którego dotyczy historia.
    history_response: odpowiedź get_player_match_stats(player_id: str, limit: int, to_timestamp: int) -> (items: lista meczów, każdy ze stats: Match Id, Match Finished At (ms), Game Mode, Map, Result, statystyki gracza).
                      Nie get_player_history: tę parsują parse_history_context i parse_history_rosters.
    """
    items = history_response.get("items", [])
    if not isinstance(items, list):
        return []

    parsed_entries: List[PlayerHistoryEntry] = []

    for item in items:
        stats = item.get("stats", {})
        m_id = stats.get("Match Id")
        finished_raw = stats.get("Match Finished At")
        game_mode = stats.get("Game Mode")

        # Pominięcie rekordów niekompletnych oraz trybów innych niż 5v5
        if not m_id or not finished_raw or game_mode != "5v5":
            continue

        # ochrona przed NoneType przy nieliczbowym stringu
        finished_raw_int = _safe_int(finished_raw)
        if finished_raw_int is None:
            continue

        finished_at = finished_raw_int // 1000

        entry = PlayerHistoryEntry(
            player_id=player_id,
            match_id=m_id,
            map=stats.get("Map"),
            rounds=_safe_int(stats.get("Rounds")),
            result=_safe_int(stats.get("Result")),
            kills=_safe_int(stats.get("Kills")),
            deaths=_safe_int(stats.get("Deaths")),
            assists=_safe_int(stats.get("Assists")),
            kd_ratio=_safe_float(stats.get("K/D Ratio")),
            kr_ratio=_safe_float(stats.get("K/R Ratio")),
            adr=_safe_float(stats.get("ADR")),
            headshots_pct=_safe_float(stats.get("Headshots %")),
            mvps=_safe_int(stats.get("MVPs")),
            finished_at=finished_at,
            final_score=_safe_int(stats.get("Final Score")),
            damage=_safe_int(stats.get("Damage")),
            headshots=_safe_int(stats.get("Headshots")),
            double_kills=_safe_int(stats.get("Double Kills")),
            triple_kills=_safe_int(stats.get("Triple Kills")),
            quadro_kills=_safe_int(stats.get("Quadro Kills")),
            penta_kills=_safe_int(stats.get("Penta Kills")),
            competition_id=stats.get("Competition Id"),
        )
        parsed_entries.append(entry)

    return parsed_entries


def parse_history_context(player_id: str, history_response: Dict[str, Any]) -> List[HistoryContext]:
    """
    Parsuje listę zakończonych meczów 5v5 gracza dla tabeli history_context.
    Dla każdego zakończonego meczu 5v5 zwraca poziom gracza oraz średni poziom jego drużyny (razem z nim) i przeciwników z chwili tamtego meczu.
    Poziomy 0 (ukryte ELO) nie wchodzą do średnich, a własny poziom 0 daje skill_level = None. Pełne składy z tej samej odpowiedzi zwraca parse_history_rosters().

    player_id:        id gracza, względem którego liczone są drużyna i przeciwnicy. Mecz, w którym go nie ma, jest pomijany.
    history_response: odpowiedź get_player_history(player_id: str, limit: int) -> (items: lista meczów, każdy z: match_id, status, game_mode, finished_at, competition_id, teams (players: player_id, skill_level)).
    """
    items = history_response.get("items", [])
    if not isinstance(items, list):
        return []

    result: List[HistoryContext] = []
    for item in items:
        if str(item.get("status", "")).lower() != "finished" or item.get("game_mode") != "5v5":
            continue
        m_id = item.get("match_id")
        finished_at = _safe_int(item.get("finished_at"))
        if not m_id or finished_at is None:
            continue

        teams = item.get("teams") or {}
        own_side = None
        levels: Dict[str, List[int]] = {"faction1": [], "faction2": []}
        own_level = None
        for side in ("faction1", "faction2"):
            for pl in (teams.get(side) or {}).get("players", []):
                lvl = _level(pl.get("skill_level"))
                if lvl is not None:
                    levels[side].append(lvl)
                if pl.get("player_id") == player_id:
                    own_side, own_level = side, lvl
        if own_side is None:
            continue
        opp_side = "faction2" if own_side == "faction1" else "faction1"
        avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None

        result.append(HistoryContext(
            player_id=player_id,
            match_id=m_id,
            finished_at=finished_at,
            skill_level=own_level,
            team_avg_level=avg(levels[own_side]),
            opp_avg_level=avg(levels[opp_side]),
            competition_id=item.get("competition_id"),
        ))
    return result


def parse_history_rosters(history_response: Dict[str, Any]) -> List[HistoryRoster]:
    """
    Zwraca pełne składy zakończonych meczów 5v5 z historii gracza: po jednym wierszu na każdego uczestnika meczu (10 na mecz) dla tabeli history_rosters.

    history_response: odpowiedź get_player_history(player_id: str, limit: int)-> (items: lista meczów, każdy z: match_id, status, game_mode, finished_at, results (winner), teams (players: player_id, skill_level)).
    Nie przyjmuje player_id: zwraca wszystkich uczestników meczów, a nie tylko gracza, do którego należy historia.
    """
    items = history_response.get("items", [])
    if not isinstance(items, list):
        return []

    result: List[HistoryRoster] = []
    for item in items:
        if str(item.get("status", "")).lower() != "finished" or item.get("game_mode") != "5v5":
            continue
        m_id = item.get("match_id")
        finished_at = _safe_int(item.get("finished_at"))
        if not m_id or finished_at is None:
            continue

        teams = item.get("teams") or {}
        winner = (item.get("results") or {}).get("winner")
        for side in ("faction1", "faction2"):
            won = int(winner == side) if winner in ("faction1", "faction2") else None
            for pl in (teams.get(side) or {}).get("players", []) or []:
                pid = pl.get("player_id")
                if pid:
                    result.append(HistoryRoster(
                        match_id=m_id, 
                        player_id=pid, 
                        team=side,
                        skill_level=_level(pl.get("skill_level")), 
                        won=won,
                        finished_at=finished_at)
                        )
    return result


# Pola lifetime zapisywane w migawkach: liczniki i sumy (pozwalają wyliczyć dowolną średnią na rundę).
# Pominięte są pola wyliczane (np. "Flashes per Round"), "Recent Results" i linki do obrazków.
LIFETIME_KEYS = {
    "Matches", "Wins", "Total Matches", "Rounds",
    "Total Rounds with extended stats", "Total Kills with extended stats", "Total Damage",
    "Total Flash Count", "Total Flash Successes", "Total Enemies Flashed",
    "Total Utility Count", "Total Utility Successes", "Total Utility Damage",
    "Total Sniper Kills", "Total Entry Count", "Total Entry Wins",
    "Total 1v1 Count", "Total 1v1 Wins", "Total 1v2 Count", "Total 1v2 Wins",
    "Kills", "Deaths", "Assists", "Headshots", "MVPs", "Triple Kills", "Quadro Kills", "Penta Kills",
    "K/D Ratio", "K/R Ratio", "Total Headshots %",
    "Average K/D Ratio", "Average K/R Ratio", "Average Headshots %", "ADR", "Win Rate %",
    "Current Win Streak", "Longest Win Streak",
}


def compact_lifetime(lifetime_stats: Dict[str, Any] | None) -> str | None:
    """
    Skraca odpowiedź lifetime do JSON-a dla lifetime_snapshots.stats_json: zostawia tylko klucze z LIFETIME_KEYS, osobno dla całego gracza ("lifetime") i dla każdej mapy 5v5 ("maps").

    lifetime_stats: odpowiedź get_player_lifetime_stats(player_id: str) -> (player_id, game_id, lifetime, segments).
    Zwraca tekst {"lifetime": {...}, "maps": {"Mirage": {...}, ...}} z wartościami tak jak z API (jako tekst)
    albo None, jeśli odpowiedź jest pusta (wtedy save_lifetime_snapshot nic nie zapisuje).
    """
    if not lifetime_stats:
        return None
    keep = lambda st: {k: v for k, v in (st or {}).items() if k in LIFETIME_KEYS}
    maps = {}
    for seg in lifetime_stats.get("segments", []) or []:
        if seg.get("type") == "Map" and seg.get("mode") == "5v5" and seg.get("label"):
            maps[seg["label"]] = keep(seg.get("stats"))
    compact = {"lifetime": keep(lifetime_stats.get("lifetime")), "maps": maps}
    return json.dumps(compact, separators=(",", ":"), ensure_ascii=False)


def lifetime_matches(lifetime_stats: Dict[str, Any] | None) -> int | None:
    """
    Liczba meczów gracza ("Matches") z lifetime jako int.

    lifetime_stats: odpowiedź get_player_lifetime_stats(player_id: str) -> (player_id, game_id, lifetime, segments).
    Zwraca None, jeśli odpowiedź jest pusta albo "Matches" nie da się zamienić na liczbę.
    Trafia do lifetime_snapshots.matches i tracked_players.last_matches (liczba meczów w chwili migawki).
    """
    if not lifetime_stats:
        return None
    return _safe_int((lifetime_stats.get("lifetime") or {}).get("Matches"))