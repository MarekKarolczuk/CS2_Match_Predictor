"""
Cechy ze statystyk 30 ostatnich gier każdego gracza (tabela player_history, pobiera ją enrich_history.py)

Z tych gier powstaje kilka grup cech:
  - forma: średnie statystyki z ostatnich 3, 5, 10, 20 i 30 gier oraz seria wygranych albo porażek
  - forma odporna: mediana i średnia bez najlepszej i najgorszej gry, na które jeden skrajny mecz nie wpływa
  - rozrzut: najlepszy i najsłabszy gracz w drużynie oraz to, jak równo grają
  - wpływ: jaką część wygranych rund drużyny gracz wygrał jako MVP
  - mapa: jak drużyna gra na mapie meczu (np. na Mirage grają lepiej niż na Dust2)
"""
import math
from statistics import fmean, median, pstdev

HISTORY_LIMIT = 30                     # tyle gier na gracza pobiera enrich_history.py
FORM_WINDOWS = (3, 5, 10, 20, 30)      # forma z ostatnich 3, 5, 10, 20 i 30 gier
ROBUST_WINDOWS = (10, 30)              # mediana i średnia bez skrajnych gier
ROBUST_STATS = ("kd", "adr", "rounds") # statystyki, dla których liczona  mediana i średnia bez najlepszej i najgorszej gry:
IMPACT_WINDOWS = (10, 30)              # część wygranych rund drużyny gracz wygrał jako MVP. Liczony jest z 10 i z 30 ostatnich gier
SMOOTHING_GAMES = 2                    # do wygranych na mapie dochodzą 2 "udawane" wygrane i 2 porażki, żeby przy małej próbie nie dostawać skrajnych wartości typu 100% albo 0%
MIN_GAMES_FOR_SPREAD = 5               # odchylenie z mniej niż 5 gier to bardziej przypadek niż styl gry
MIN_GAMES_TO_TRIM = 5                  # po odcięciu 2 skrajnych gier z mniejszej liczby zostałoby za mało


# ------------------------------------------------
# Funkcje pomocnicze
# ------------------------------------------------

def games_before(games: list[dict], started_at: int, limit: int = HISTORY_LIMIT) -> list[dict]:
    """
    Zwraca gry zakończone przed startem meczu (finished_at < started_at), gdzie limit to maksymalna liczba gier do zwrócenia.
    To jest granica anty-leakage dla historii: nie można wziąć gry, która skończyła się po rozpoczęciu meczu.
    """
    earlier = [g for g in games if g["finished_at"] < started_at]
    earlier.sort(key=lambda g: g["finished_at"], reverse=True)
    return earlier[:limit]


def mean_or_none(values) -> float | None:
    """Średnia z wartości bez None. Bez wartości zwraca None (nie 0), żeby brak danych nie był liczony jako 0."""
    values = [v for v in values if v is not None]
    return fmean(values) if values else None


def per_round(value: float | None, rounds: int | None) -> float | None:
    """Przelicza wartość na rundę, żeby mecz 13:2 dało się porównać z meczem 16:14. Bez rund -> None."""
    if value is None or not rounds:
        return None
    return value / rounds


def multi_kills(game: dict) -> int | None:
    """Zlicza multikille, czyli rundy z min. 3 zabójstwami (3k + 4k + 5k). None, gdy brakuje któregoś pola."""
    counts = [game["triple_kills"], game["quadro_kills"], game["penta_kills"]]
    return None if None in counts else sum(counts)


# Statystyki z jednej gry: nazwa w kolumnach (np. form10_kd) -> jak ją policzyć z wiersza player_history.
GAME_STATS = {
    "winrate": lambda g: g["result"],
    "rounds": lambda g: per_round(g["final_score"], g["rounds"]),   # udział wygranych rund (13:11 -> 0,54)
    "kd": lambda g: g["kd_ratio"],
    "kr": lambda g: g["kr_ratio"],
    "adr": lambda g: g["adr"],
    "hs": lambda g: g["headshots_pct"],
    "mvp": lambda g: per_round(g["mvps"], g["rounds"]),
    "ast": lambda g: per_round(g["assists"], g["rounds"]),
    "multi": lambda g: per_round(multi_kills(g), g["rounds"]),
}


# ------------------------------------------------
# Forma (okna gier, najlepszy i najsłabszy gracz, seria)
# ------------------------------------------------

def win_streak(games: list[dict]) -> int:
    """Seria liczona od najnowszej gry: 3 = trzy wygrane z rzędu, -2 = dwie porażki z rzędu."""
    streak = 0
    for game in games:
        if game["result"] is None:
            break
        step = 1 if game["result"] == 1 else -1
        if streak and (streak > 0) != (step > 0):
            break
        streak += step
    return streak


def player_form(games: list[dict], window: int) -> dict:
    """Liczy formę jednego gracza z jego ostatnich gier (średnia każdej statystyki z GAME_STATS)."""
    last = games[:window]
    return {name: mean_or_none([stat(g) for g in last]) for name, stat in GAME_STATS.items()}


def player_spread(games: list[dict], key: str) -> float | None:
    """
    Odchylenie standardowe jednej statystyki gracza. Duże = gra nierówno (raz K/D 2,0, raz 0,5),
    małe = gra stabilnie. Przy mniej niż 5 grach zwraca None.
    """
    values = [g[key] for g in games if g[key] is not None]
    return pstdev(values) if len(values) >= MIN_GAMES_FOR_SPREAD else None


def team_form_features(with_games: list[list[dict]]) -> dict:
    """
    Forma drużyny: średnia z graczy w każdym oknie, do tego najlepszy i najsłabszy gracz z 30 gier,
    stabilność (kd_std, adr_std) i seria. Najlepszy i najsłabszy pokazują to, czego średnia nie widzi,
    np. jednego gracza, który ciągnie całą drużynę.
    """
    row = {}
    forms = {window: [player_form(games, window) for games in with_games] for window in FORM_WINDOWS}
    for window in FORM_WINDOWS:
        for name in GAME_STATS:
            row[f"form{window}_{name}"] = mean_or_none([f[name] for f in forms[window]])
    for name in GAME_STATS:
        values = [f[name] for f in forms[HISTORY_LIMIT] if f[name] is not None]
        row[f"top30_{name}"] = max(values) if values else None
        row[f"low30_{name}"] = min(values) if values else None
    row["kd_std"] = mean_or_none([player_spread(games, "kd_ratio") for games in with_games])
    row["adr_std"] = mean_or_none([player_spread(games, "adr") for games in with_games])
    row["streak"] = mean_or_none([win_streak(games) for games in with_games])
    return row


# ------------------------------------------------
# Forma odporna (mediana i średnia bez skrajnych gier)
# ------------------------------------------------

def trimmed_mean(values: list[float]) -> float | None:
    """Średnia bez jednej najwyższej i jednej najniższej wartości. Przy mniej niż 5 wartościach zwraca None."""
    if len(values) < MIN_GAMES_TO_TRIM:
        return None
    ordered = sorted(values)
    return fmean(ordered[1:-1])


def player_robust_form(games: list[dict], window: int) -> dict:
    """Mediana i średnia bez skrajnych gier z ostatnich gier gracza (dla kd, adr i rounds)."""
    row = {}
    for name in ROBUST_STATS:
        values = [v for v in (GAME_STATS[name](g) for g in games[:window]) if v is not None]
        row[f"med{window}_{name}"] = median(values) if values else None
        row[f"trim{window}_{name}"] = trimmed_mean(values)
    return row


def team_robust_features(with_games: list[list[dict]]) -> dict:
    """
    Forma odporna drużyny. Jeden fatalny mecz (np. K/D 0,2) przesuwa średnią z 10 gier o 1/10 różnicy,
    a mediany nie rusza wcale. Średnia bez skrajnych gier jest gdzieś pomiędzy.
    """
    row = {}
    for window in ROBUST_WINDOWS:
        players = [player_robust_form(games, window) for games in with_games]
        for kind in ("med", "trim"):
            for name in ROBUST_STATS:
                column = f"{kind}{window}_{name}"
                row[column] = mean_or_none([p[column] for p in players])
    return row


# ------------------------------------------------
# Wpływ na wygrane rundy (MVP)
# ------------------------------------------------

def mvp_share(games: list[dict]) -> float | None:
    """
    Jaką część wygranych rund swojej drużyny gracz wygrał jako MVP. MVP rundy dostaje zawsze ktoś
    z drużyny, która tę rundę wygrała, więc suma MVP drużyny = jej wygrane rundy (final_score).
    Liczone jako suma przez sumę, bo gra z 2 wygranymi rundami nie może ważyć tyle co gra z 13.
    """
    known = [g for g in games if g["mvps"] is not None and g["final_score"] is not None]
    won_rounds = sum(g["final_score"] for g in known)
    return sum(g["mvps"] for g in known) / won_rounds if won_rounds else None


def team_impact_features(with_games: list[list[dict]]) -> dict:
    """
    Średni i największy udział w MVP, czyli czy drużyna ma gracza, który ją "niesie".
    Przeciętnie wychodzi ok. 0,2, bo MVP rund dzieli się na 5 graczy.
    """
    shares = {window: [mvp_share(games[:window]) for games in with_games] for window in IMPACT_WINDOWS}
    known30 = [share for share in shares[30] if share is not None]
    return {
        "impact10": mean_or_none(shares[10]),
        "impact30": mean_or_none(shares[30]),
        "impact30_max": max(known30) if known30 else None,
    }


# ------------------------------------------------
# Mapa meczu
# ------------------------------------------------

def map_days_since(games: list[dict], map_name: str, started_at: int) -> float | None:
    """
    Ile dni minęło od ostatniej gry gracza na tej mapie, w logarytmie. None, jeśli mapy nie było
    w jego grach. Logarytm, bo 1 vs 3 dni to większa różnica niż 30 vs 32.
    Logarytm spłaszcza duże wartości i mocniej rozciąga małe
    """
    on_map = [g for g in games if g["map"] == map_name]
    return math.log1p((started_at - on_map[0]["finished_at"]) / 86400) if on_map else None


def team_map_features(with_games: list[list[dict]], map_name: str, started_at: int) -> dict:
    """
    Gra drużyny na mapie meczu. Liczona ze wszystkich gier drużyny na tej mapie razem, bo jeden gracz ma ich
    w 30 grach za mało. Wygrane są wygładzone (SMOOTHING_GAMES), żeby 1 wygrana z 1 gry nie dawała 100%.
    """
    all_games = [g for games in with_games for g in games[:HISTORY_LIMIT]]
    on_map = [g for g in all_games if g["map"] == map_name and g["result"] is not None]
    wins = sum(g["result"] for g in on_map)
    return {
        "map_games": len(on_map),
        "map_winrate": (wins + SMOOTHING_GAMES) / (len(on_map) + 2 * SMOOTHING_GAMES),
        "map_kd": mean_or_none([g["kd_ratio"] for g in on_map]),
        "map_adr": mean_or_none([g["adr"] for g in on_map]),
        "map_rounds": mean_or_none([GAME_STATS["rounds"](g) for g in on_map]),
        "map_share": len(on_map) / len(all_games) if all_games else None,
        "map_days_since": mean_or_none([map_days_since(games, map_name, started_at) for games in with_games]),
    }


# ------------------------------------------------
# Wszystko razem dla jednej drużyny
# ------------------------------------------------

def team_history_features(histories: list[list[dict]], map_name: str, started_at: int) -> dict:
    """
    Wszystkie cechy jednej drużyny z historii gier. histories: dla każdego z 5 graczy jego gry sprzed
    meczu, od najnowszej. Gracz bez gier nie wchodzi do średnich, a hist_players mówi, ilu graczy w ogóle
    ma historię.
    """
    with_games = [games for games in histories if games]
    row = {"hist_players": len(with_games),
           "hist_games": mean_or_none([len(games) for games in with_games])}
    row.update(team_form_features(with_games))
    row.update(team_robust_features(with_games))
    row.update(team_impact_features(with_games))
    row.update(team_map_features(with_games, map_name, started_at))
    return row
