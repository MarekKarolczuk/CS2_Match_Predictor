"""
Cechy z tego, kiedy gracze grali przed meczem. Liczone z czasu końca tych samych 30 gier, z których
history_features.py liczy formę, a godziny są w czasie polskim (LOCAL_TIMEZONE).

Dwie grupy cech i pora meczu:
  - czas: jak dawno i jak dużo gracze grali, czy grają w nocy i czy to ich zwykła pora
  - zmęczenie: ile gier mają już w obecnej sesji, ile w nocy i ile odpoczęli przed sesją
  - pora: godzina i dzień tygodnia samego meczu.

"""
import math
from datetime import datetime
from zoneinfo import ZoneInfo

from src.features.dataset_settings import FATIGUE_NAMES, LOCAL_TIMEZONE, TIME_NAMES
from src.features.history_features import mean_or_none

ZONE = ZoneInfo(LOCAL_TIMEZONE)
NIGHT_HOURS = range(1, 9)           # noc to 22 to juz noc a 7 i 8 to rano, ale gracze chodza pozniej spać i pozniej wstają (mozna było to wywnioskowac na podstawie zbierania danych)
SESSION_BREAK_MINUTES = 60          # dłuższa przerwa między grami = koniec sesji
GAME_MINUTES = 40                   # typowy mecz trwa ok. 40 min


def local_hour(timestamp: int) -> int:
    """Zwraca godzinę (0-23) w strefie LOCAL_TIMEZONE."""
    return datetime.fromtimestamp(timestamp, ZONE).hour


def hour_distance(a: int, b: int) -> int:
    """Odległość dwóch godzin na tarczy zegara, np. między 23 a 1 są 2 godziny, a nie 22."""
    d = abs(a - b) % 24
    return min(d, 24 - d)


def player_time_features(games: list[dict], started_at: int) -> dict | None:
    """Kiedy i ile grał jeden gracz przed meczem (gry od najnowszej). Bez gier zwraca None."""
    if not games:
        return None
    hours_ago = [(started_at - g["finished_at"]) / 3600 for g in games]
    hour_now = local_hour(started_at)
    hours = [local_hour(g["finished_at"]) for g in games]
    return {
        "hours_since": math.log1p(hours_ago[0]), # logarytm, bo przerwa 2 h vs 5 h znaczy więcej niż 50 h vs 53 h
        "games_3h": sum(h < 3 for h in hours_ago),
        "games_24h": sum(h < 24 for h in hours_ago),
        "games_7d": sum(h < 7 * 24 for h in hours_ago),
        "night_share": sum(h in NIGHT_HOURS for h in hours) / len(hours),
        "hour_offset": mean_or_none([hour_distance(h, hour_now) for h in hours]),# średnio o ile godzin gry gracza są oddalone od godziny meczu (0 = jego zwykła pora grania)
    }


def current_session(games: list[dict], started_at: int) -> list[dict]:
    """
    Zwraca gry z sesji, w której gracz jest w chwili startu meczu (od najnowszej). Pusta lista, jeśli
    od końca ostatniej gry do startu meczu minęło więcej niż SESSION_BREAK_MINUTES.
    """
    session, next_start = [], started_at
    for game in games:
        if next_start - game["finished_at"] > SESSION_BREAK_MINUTES * 60:
            break
        session.append(game)
        next_start = game["finished_at"] - GAME_MINUTES * 60
    return session


def player_session_features(games: list[dict], started_at: int) -> dict | None:
    """Zmęczenie jednego gracza z jego gier sprzed meczu. Bez gier zwraca None."""
    if not games:
        return None
    session = current_session(games, started_at)
    earlier = games[len(session):]
    # sesja zaczęła się startem jej najstarszej gry, a bez sesji liczy się przerwa przed samym meczem
    session_start = session[-1]["finished_at"] - GAME_MINUTES * 60 if session else started_at
    rest_hours = max(session_start - earlier[0]["finished_at"], 0) / 3600 if earlier else None
    day_ago = started_at - 24 * 3600
    return {
        "session_games": len(session),
        "night_games_24h": sum(1 for g in games if g["finished_at"] >= day_ago and local_hour(g["finished_at"]) in NIGHT_HOURS),
        "rest_before_session": math.log1p(rest_hours) if rest_hours is not None else None,
    }


def team_time_features(histories: list[list[dict]], started_at: int) -> dict:
    """Czas i zmęczenie drużyny, czyli średnia z graczy, którzy mają jakieś gry."""
    times = [p for p in (player_time_features(games, started_at) for games in histories) if p]
    sessions = [p for p in (player_session_features(games, started_at) for games in histories) if p]
    row = {name: mean_or_none([p[name] for p in times]) for name in TIME_NAMES}
    row.update({name: mean_or_none([p[name] for p in sessions]) for name in FATIGUE_NAMES})
    return row


def match_time_features(started_at: int) -> dict:
    """
    Pora meczu (godzina i dzień tygodnia). Jest wspólna dla obu drużyn
    """
    moment = datetime.fromtimestamp(started_at, ZONE)
    return {"hour": moment.hour, "weekday": moment.weekday()}
