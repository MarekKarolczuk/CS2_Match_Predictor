"""
Cechy z całej kariery gracza na FACEIT (lifetime): sumy ze wszystkich jego meczów, osobno dla wszystkich
map i dla każdej mapy. Tylko tutaj są clutche, otwarcia rund, granaty, oślepienia i snajperka, bo w historii
statystyk z ostatnich gier ich nie ma.

Trzy grupy cech:
  - kariera: K/R, ADR, liczba meczów i wygrane
  - styl: clutche 1v1 i 1v2, otwarcia rund (entry), granaty, oślepienia i snajperka
  - mapa z kariery: jak gracz radzi sobie na mapie meczu na tle wszystkich swoich map

"""
import math

from src.features.history_features import SMOOTHING_GAMES, mean_or_none
from src.features.lobby_features import difference_or_none


# nazwy pól z lifetime, których plik używa w kilku miejscach
EXT_ROUNDS = "Total Rounds with extended stats"
EXT_KILLS = "Total Kills with extended stats"
DAMAGE = "Total Damage"
ENTRY_COUNT = "Total Entry Count"

# Sumy z całej kariery i kolumna player_match_stats z tym, co jeden mecz do danej sumy dodał.
# None znaczy, że mecz dodał do sumy 1, bo to po prostu jeden mecz więcej.
CAREER_SUMS = {
    "Matches": None,
    EXT_ROUNDS: "rounds",
    EXT_KILLS: "kills",
    DAMAGE: "damage",
    "Total 1v1 Count": "c1v1_count",
    "Total 1v1 Wins": "c1v1_wins",
    "Total 1v2 Count": "c1v2_count",
    "Total 1v2 Wins": "c1v2_wins",
    ENTRY_COUNT: "entry_count",
    "Total Entry Wins": "entry_wins",
    "Total Utility Count": "utility_count",
    "Total Utility Damage": "utility_damage",
    "Total Enemies Flashed": "enemies_flashed",
    "Total Sniper Kills": "sniper_kills",
}
# To samo dla jednej mapy. Wins to wygrane na mapie, więc mecz dodał do nich swój wynik: 1 albo 0.
MAP_SUMS = {
    "Matches": None,
    "Wins": "result",
    "Rounds": "rounds",
    "Kills": "kills",
    DAMAGE: "damage",
    EXT_ROUNDS: "rounds",
}

MATCH_COLUMNS = sorted({c for c in (*CAREER_SUMS.values(), *MAP_SUMS.values()) if c})   # kolumny player_match_stats potrzebne do odjęcia meczu. db_inputs.py czyta z tej tabeli tylko je
MIN_ATTEMPTS = 20                                                                       # udział z mniej niż 20 prób, np. sytuacji 1v1, to głównie przypadek
MIN_ROUNDS = 200                                                                        # wartości na rundę dopiero od 200 rund, czyli od ok. 10 meczów

MEAN_NAMES = ("career_kr", "career_adr", "career_matches", "clutch_1v1", "clutch_1v2", "entry_success", # cechy liczone dla drużyny jako średnia z graczy, role i słabe ogniwo liczy osobno team_lifetime_features
              "utility_round", "utility_damage_round", "flashed_round", "map_life_winrate",
              "map_life_matches", "map_life_kr_rel", "map_life_adr_rel", "career_winrate", "map_life_share")


def map_segment_name(map_name: str) -> str:
    """Nazwa mapy z meczu (de_mirage) w takiej postaci jak w lifetime, małymi literami (mirage)."""
    return map_name.removeprefix("de_").lower()


def read_sums(stats: dict | None, keys) -> dict:
    """
    Wybrane sumy z lifetime jako liczby. API podaje je jako tekst, np. "911". Gdy pola nie ma albo tekst
    nie jest liczbą, suma dostaje None zamiast błędu, żeby jedno dziwne pole nie psuło całego gracza.
    """
    sums = {}
    for key in keys:
        try:
            sums[key] = float((stats or {})[key])
        except (KeyError, TypeError, ValueError):
            sums[key] = None
    return sums


def lifetime_numbers(compact: dict) -> dict:
    """
    Zamienia lifetime z tekstu na liczby. Zostawia tylko sumy z CAREER_SUMS (cała kariera) i MAP_SUMS (każda mapa osobno).
    Nazwy map są zamieniane na małe litery, bo w migawce z API są różnie: np. "Dust2" i "dust2"

    """
    maps = compact.get("maps") or {}
    return {"career": read_sums(compact.get("lifetime"), CAREER_SUMS), "maps": {name.lower(): read_sums(stats, MAP_SUMS) for name, stats in maps.items()}}


def snapshot_has_match(compact: dict, result: int) -> bool:
    """
    Sprawdza, czy migawka zawiera już ten mecz po wygranej seria zwycięstw musi wynosić co najmniej 1,
    a po porażce 0. Gdyby FACEIT nie zdążył przeliczyć statystyk przed migawką, migawka byłaby stanem
    sprzed meczu, a odjęcie meczu dałoby złe liczby.
    Seria wyłapuje taką migawkę tylko wtedy, gdy mecz skończył się inaczej niż poprzednia gra gracza,
    czyli mniej więcej w co drugim przypadku. Dlatego gdy przy budowie zbioru prawie żadna migawka nie
    odpada z tego powodu, takich migawek prawie nie ma.
    """
    try:
        streak = int((compact.get("lifetime") or {})["Current Win Streak"])
    except (KeyError, TypeError, ValueError):
        return False
    return streak >= 1 if result == 1 else streak == 0


def subtract_match(sums: dict, columns: dict, match: dict) -> dict | None:
    """
    Odejmuje od sum to, co dodał do nich mecz. Gdy brakuje sumy albo liczby z meczu, None dostaje tylko
    ta jedna suma. Gdy któraś suma wychodzi ujemna, migawka nie pasuje do meczu i funkcja zwraca None.
    """
    before = {}
    for key, column in columns.items():
        added = 1 if column is None else match.get(column)
        if sums[key] is None or added is None:
            before[key] = None
            continue
        before[key] = sums[key] - added
        if before[key] < 0:
            return None
    return before


def lifetime_before_match(compact: dict, match: dict, map_name: str) -> tuple[dict | None, str]:
    """
    Lifetime sprzed meczu odtworzony z migawki zrobionej po meczu: od sum kariery i od sum mapy meczu
    odejmuje statystyki tego meczu. Pozostałe mapy zostają bez zmian, bo mecz ich nie dotyczył.
    "compact" to migawka w postaci z compact_lifetime, a "match" to wiersz player_match_stats tego gracza.
    Zwraca (lifetime sprzed meczu, "ok") albo (None, powód).
    """
    # migawka zrobiona, zanim FACEIT doliczył mecz. Odjęcie takiego meczu dałoby złe liczby
    if not snapshot_has_match(compact, match["result"]):
        return None, "migawka bez tego meczu"
    numbers = lifetime_numbers(compact)
    segment = map_segment_name(map_name)
    # mecz na tej mapie musiałby ją dodać do migawki, więc brak mapy znaczy, że migawka nie pasuje
    if segment not in numbers["maps"]:
        return None, "brak mapy meczu w migawce"
    # mecz dodał się i do sum całej kariery, i do sum swojej mapy, więc odejmowany jest w obu miejscach
    career = subtract_match(numbers["career"], CAREER_SUMS, match)
    on_map = subtract_match(numbers["maps"][segment], MAP_SUMS, match)
    if career is None or on_map is None:
        return None, "ujemna suma po odjęciu meczu"
    numbers["career"], numbers["maps"][segment] = career, on_map
    return numbers, "ok"

def ratio(part: float | None, whole: float | None, minimum: float) -> float | None:
    """
    Udział part w whole, np. wygrane clutche we wszystkich clutchach. Zwraca None, gdy którejś liczby
    brakuje albo whole jest mniejsze niż minimum, bo z kilku prób wychodzi głównie przypadek.
    """
    if part is None or whole is None or whole < minimum:
        return None
    return part / whole


def player_career(lifetime: dict) -> dict:
    """
    Kariera i styl jednego gracza z sum sprzed meczu. Wartości na rundę są liczone z rund ze statystykami
    rozszerzonymi, bo zabójstwa, obrażenia, clutche i granaty w tych sumach pochodzą tylko z takich meczów.
    Dzięki temu licznik i mianownik zawsze dotyczą tych samych meczów.
    """
    c = lifetime["career"]
    rounds, kills = c[EXT_ROUNDS], c[EXT_KILLS]
    enough_rounds = rounds is not None and rounds >= MIN_ROUNDS
    return {
        "career_kr": ratio(kills, rounds, MIN_ROUNDS),
        "career_adr": ratio(c[DAMAGE], rounds, MIN_ROUNDS), 
        "career_matches": math.log1p(c["Matches"]) if c["Matches"] is not None else None,    # logarytm, bo 50 i 500 meczów to duża różnica, a 3000 i 3450 prawie żadna
        "clutch_1v1": ratio(c["Total 1v1 Wins"], c["Total 1v1 Count"], MIN_ATTEMPTS),
        "clutch_1v2": ratio(c["Total 1v2 Wins"], c["Total 1v2 Count"], MIN_ATTEMPTS),
        "entry_success": ratio(c["Total Entry Wins"], c[ENTRY_COUNT], MIN_ATTEMPTS),    
        "entry_rate": ratio(c[ENTRY_COUNT], rounds, MIN_ROUNDS),                             # jak często gracz otwiera rundę; drużyna dostaje maksimum, czyli swojego entry fraggera
        "utility_round": ratio(c["Total Utility Count"], rounds, MIN_ROUNDS),
        "utility_damage_round": ratio(c["Total Utility Damage"], rounds, MIN_ROUNDS),
        "flashed_round": ratio(c["Total Enemies Flashed"], rounds, MIN_ROUNDS),   
        "sniper_share": ratio(c["Total Sniper Kills"], kills, 1) if enough_rounds else None, # udział zabójstw ze snajperki we wszystkich; próg jak przy reszcie liczony w rundach
    }


def player_map_career(lifetime: dict, map_name: str) -> dict:
    """
    Mapa meczu w karierze gracza ile razy ją grał, jak często na niej wygrywa i czy gra na niej lepiej
    niż zwykle. Wygrane są wygładzone tak jak map_winrate (2 udawane wygrane i 2 porażki).
    K/R i ADR na mapie są porównane z K/R i ADR tego samego gracza na wszystkich mapach, więc plus znaczy,
    że ta mapa wychodzi mu lepiej niż inne, a nie, że jest ogólnie dobrym graczem.
    """
    maps = lifetime["maps"]
    # mapy, której gracz nigdy nie grał, nie ma w lifetime; to 0 meczów i 0 wygranych, a nie brak danych
    on_map = maps.get(map_segment_name(map_name)) or dict.fromkeys(MAP_SUMS, 0.0)
    matches, wins = on_map["Matches"], on_map["Wins"]

    def total(key):
        return sum(segment[key] or 0.0 for segment in maps.values())

    # K/R ze wszystkich rund, a ADR tylko z rund ze statystykami rozszerzonymi, bo tylko z nich są obrażenia
    kr_all = ratio(total("Kills"), total("Rounds"), MIN_ROUNDS)
    adr_all = ratio(total(DAMAGE), total(EXT_ROUNDS), MIN_ROUNDS)
    kr_map = ratio(on_map["Kills"], on_map["Rounds"], MIN_ROUNDS)
    adr_map = ratio(on_map[DAMAGE], on_map[EXT_ROUNDS], MIN_ROUNDS)
    known = matches is not None and wins is not None
    return {
        "map_life_winrate": (wins + SMOOTHING_GAMES) / (matches + 2 * SMOOTHING_GAMES) if known else None,
        "map_life_matches": math.log1p(matches) if matches is not None else None,
        "map_life_kr_rel": difference_or_none(kr_map, kr_all),
        "map_life_adr_rel": difference_or_none(adr_map, adr_all), 
        "career_winrate": (total("Wins") + SMOOTHING_GAMES) / (total("Matches") + 2 * SMOOTHING_GAMES), # wygrane z całej kariery (suma ze wszystkich map), wygładzone tak samo jak map_life_winrate
        "map_life_share": ratio(matches, total("Matches"), 1),                                          # jaka część meczów gracza to mapa meczu, mapa nigdy niegrana daje 0, a nie brak danych
    }


def team_lifetime_features(team: list[dict], map_name: str) -> dict:
    """
    Kariera, styl i mapa z kariery dla jednej drużyny. Każdy gracz ma klucz lifetime ze stanem sprzed meczu
    albo None. Gracz bez lifetime nie wchodzi do liczenia, tak samo jak gracz bez gier przy formie.
    Większość cech to średnia z graczy, ale role liczą się po najlepszym: drużyna ma AWP-ka albo entry
    fraggera nawet wtedy, gdy to tylko jeden gracz, a średnia z pięciu by to rozmyła.
    """
    players = [dict(player_career(p["lifetime"]), **player_map_career(p["lifetime"], map_name)) for p in team if p.get("lifetime") is not None]

    def known(name):
        return [p[name] for p in players if p[name] is not None]

    row = {name: mean_or_none(known(name)) for name in MEAN_NAMES}
    row["entry_rate_max"] = max(known("entry_rate"), default=None)
    row["sniper_max"] = max(known("sniper_share"), default=None)
    row["map_life_matches_min"] = min(known("map_life_matches"), default=None) # gracz, który tej mapy prawie nie gra, to słabe ogniwo, którego średnia nie pokaże
    return row
