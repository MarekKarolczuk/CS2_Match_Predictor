"""
Cechy z ostatnich meczów gracza, ale nie z jego statystyk, tylko z tego, z kim i przeciw komu grał.
Dane pochodzą z endpointu /history (tabele history_context i history_rosters).

Dwie grupy cech:
  - kontekst: jak mocnych rywali gracz ostatnio spotykał, jak sobie z nimi radził i czy jego poziom ostatnio rósł albo spadał
  - party: którzy gracze z drużyny grają ze sobą regularnie, czyli przyszli na mecz razem.

Jedna gra z /history to słownik z polami: match_id, finished_at, skill_level (poziom gracza w tamtej grze),
team_avg_level i opp_avg_level (średni poziom jego drużyny i rywali), team (po której stronie grał) i won (czy wygrana).
"""
from itertools import combinations

from src.features.dataset_settings import CONTEXT_DAYS, CONTEXT_NAMES
from src.features.history_features import SMOOTHING_GAMES, mean_or_none

CONTEXT_LIMIT = 30          # tyle gier na gracza, tak samo jak w player_history
PREMADE_MIN_GAMES = 2       # 2 wspólne gry po tej samej stronie to już raczej party niż przypadek


def context_before(games: list[dict], started_at: int, match_id: str | None = None) -> list[dict]:
    """
    Zwraca gry, które wolno wziąć dla meczu zakończone przed jego startem.
    Inne niż ten mecz i nie starsze niż CONTEXT_DAYS dni. Od najnowszej gry do najstarszej CONTEXT_LIMIT.
    """
    oldest = started_at - CONTEXT_DAYS * 86400  # 86400 sekund w dniu
    allowed = [g for g in games if oldest <= g["finished_at"] < started_at and g["match_id"] != match_id]
    allowed.sort(key=lambda g: g["finished_at"], reverse=True)
    return allowed[:CONTEXT_LIMIT]


def player_context(games: list[dict], level_now: int | None) -> dict:
    """Siła ostatnich rywali jednego gracza i to, jak w tym czasie zmienił się jego poziom."""
    with_opponents = [g for g in games if g["opp_avg_level"] is not None]
    with_both = [g for g in with_opponents if g["team_avg_level"] is not None]
    stronger = [g["won"] for g in with_both if g["opp_avg_level"] > g["team_avg_level"] and g["won"] is not None] # wyniki (1 albo 0) z gier, w których rywale mieli wyższy średni poziom niż drużyna gracza
    levels = [g["skill_level"] for g in games if g["skill_level"] is not None]
    return {
        "opp_level": mean_or_none([g["opp_avg_level"] for g in with_opponents]),                      # średni poziom rywali np.  (7 + 5 + 8) / 3  = 6.667
        "level_gap": mean_or_none([g["opp_avg_level"] - g["team_avg_level"] for g in with_both]),     # rywale minus własna drużyna: (1 + (-1) + 2) / 3 =  0.667
        "level_change": level_now - levels[-1] if level_now is not None and levels else None,         # poziom teraz (7) minus poziom w najstarszej grze (5), przeważnie bedzie 0
        "strong_winrate": (sum(stronger) + SMOOTHING_GAMES) / (len(stronger) + 2 * SMOOTHING_GAMES),  # wygrane z mocniejszymi rywalami, wygładzone tak samo jak wygrane na mapie
    }


def premade_groups(contexts: list[list[dict]]) -> dict:
    """
    Sprawdza, czy w drużynie są gracze, którzy grają razem (duo, trio i większe stacki).
    Party nie widać w lobby, więc funkcja zgaduje je z historii: jeśli 2 graczy z drużyny w ostatnich
    grach co najmniej PREMADE_MIN_GAMES razy grało po tej samej stronie, to raczej nie przypadek, tylko party.

    Zwraca dwie liczby:
      - premade_pairs: ile par graczy gra razem w stacku każdy gra z każdym, więc duo to 1 para, trio 3, czwórka 6, a pełna piątka 10 par
      - premade_size: jak duży jest największy stack: 1 to same solo, 2 duo, 3 trio, 4 czwórka, 5 piątka.
    Druga liczba sama nie odróżnia trio od trio z duo (obie dają 3), dlatego jest też pierwsza (3 i 4).
    """
    sides = [{g["match_id"]: g["team"] for g in games if g["team"] is not None} for games in contexts]
    pairs = []
    for a, b in combinations(range(len(sides)), 2):
        together = sum(1 for match_id, team in sides[a].items() if sides[b].get(match_id) == team)
        if together >= PREMADE_MIN_GAMES:
            pairs.append((a, b))
    # pary A-B i B-C to jedna grupa 3 graczy, nawet jeśli A i C razem nie grali
    groups = {i: {i} for i in range(len(sides))}
    for a, b in pairs:
        merged = groups[a] | groups[b]
        for i in merged:
            groups[i] = merged
    return {"premade_pairs": len(pairs),"premade_size": max((len(group) for group in groups.values()), default=1)}


def team_context_features(contexts: list[list[dict]], levels_now: list[int | None]) -> dict:
    """
    Kontekst i party jednej drużyny. contexts: gry z /history każdego gracza sprzed meczu,
    levels_now to poziomy graczy z lobby w tej samej kolejności. Gracz bez gier nie wchodzi do średnich.
    """
    players = [player_context(games, level) for games, level in zip(contexts, levels_now) if games]
    row = {name: mean_or_none([p[name] for p in players]) for name in CONTEXT_NAMES}
    row.update(premade_groups(contexts))
    return row
