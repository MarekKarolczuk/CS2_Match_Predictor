"""
Role gracza oraz jego mocne i słabe strony, liczone z lifetime. To tylko opis gracza w aplikacji, model go
nie dostaje i szansa na wygraną od niego nie zależy.

Rola mówi, jak gracz gra (np. często otwiera rundy), a mocne i słabe strony, jak dobrze mu to wychodzi.
"""
from src.features.lifetime_features import EXT_ROUNDS, player_career, ratio

# progi pochodzą z notebooks/role_graczy.ipynb

# Minimum to decyzja podjęta w notatniku. Oba warunki muszą być spełnione, żeby gracz dostał rolę.
MIN_MATCHES = 100
MIN_ROLE_ROUNDS = 2200      # 100 meczów po średnio 22 rundy

ROLE_METRICS = {
    "Snajper": "sniper_share",              # część zabójstw ze snajperki
    "Entry fragger": "entry_rate",          # próby otwarcia na rundę, udane i nieudane
    "Support": "utility_damage_round",      # obrażenia z granatów na rundę
    "Ostatni żywy": "last_alive_rate",      # sytuacje 1v1 i 1v2 na rundę, wygrane i przegrane
}

# Próg roli to 90. percentyl graczy z tej samej grupy, więc w każdej grupie daną rolę ma ok. 10% graczy.
ROLE_THRESHOLDS = {
    (1, 4): {"Snajper": 0.2441, "Entry fragger": 0.2455, "Support": 5.6874, "Ostatni żywy": 0.0770},
    (5, 7): {"Snajper": 0.2346, "Entry fragger": 0.2512, "Support": 5.9784, "Ostatni żywy": 0.0777},
    (8, 9): {"Snajper": 0.2165, "Entry fragger": 0.2528, "Support": 6.0736, "Ostatni żywy": 0.0764},
    (10, 10): {"Snajper": 0.2157, "Entry fragger": 0.2546, "Support": 6.0035, "Ostatni żywy": 0.0743},
}

SKILL_NAMES = {"career_kr": "K/R", "career_adr": "ADR", "entry_success": "skuteczność otwarć"}

# Te same grupy poziomów co przy rolach miary to (15. percentyl, 85. percentyl) graczy z grupy.
SKILL_THRESHOLDS = {
    (1, 4): {"career_kr": (0.5899, 0.7265), "career_adr": (67.1680, 80.0505), "entry_success": (0.4218, 0.5093)},
    (5, 7): {"career_kr": (0.6648, 0.7721), "career_adr": (74.0221, 84.1980), "entry_success": (0.4633, 0.5315)},
    (8, 9): {"career_kr": (0.6886, 0.7940), "career_adr": (76.1274, 86.1194), "entry_success": (0.4775, 0.5420)},
    (10, 10): {"career_kr": (0.7052, 0.8115), "career_adr": (77.4849, 87.4556), "entry_success": (0.4876, 0.5522)},
}


def thresholds_for(table: dict, level: int | None) -> dict:
    """
    Progi dla przedziału, w którym jest poziom gracza, np. poziom 6 bierze z ROLE_THRESHOLDS wiersz (5, 7).
    Przy ukrytym poziomie (None) pusty słownik, bo nie wiadomo, z kim gracza porównać.
    """
    if level is None:
        return {}
    return next((row for (lowest, highest), row in table.items() if lowest <= level <= highest), {})


def role_stats(lifetime: dict | None) -> dict:
    """
    Miary z player_career i last_alive_rate, czyli jak często gracz zostaje sam na końcu rundy.
    Przykład: 40 sytuacji 1v1 i 35 sytuacji 1v2 w 1000 rund daje 0,075. Pusty słownik, gdy gracz nie ma lifetime albo nie spełnia minimum.
    """
    if not lifetime:
        return {}
    career = lifetime["career"]
    matches, rounds = career["Matches"], career[EXT_ROUNDS]
    if matches is None or rounds is None or matches < MIN_MATCHES or rounds < MIN_ROLE_ROUNDS:
        return {}
    stats = player_career(lifetime)
    counts = [career["Total 1v1 Count"], career["Total 1v2 Count"]]
    last_alive = None if None in counts else sum(counts)
    stats["last_alive_rate"] = ratio(last_alive, rounds, MIN_ROLE_ROUNDS)
    return stats


def player_roles(lifetime: dict | None, level: int | None) -> list[str]:
    """
    Wszystkie role gracza, od żadnej do czterech, w kolejności z ROLE_METRICS. Próg trzeba przekroczyć, sama
    równość nie wystarcza. lifetime ma postać z lifetime_numbers, tak jak player["lifetime"] z API.
    Gracz z ukrytym poziomem (None) dostaje pustą listę.
    """
    stats = role_stats(lifetime)
    return [role for role, threshold in thresholds_for(ROLE_THRESHOLDS, level).items()
            if stats.get(ROLE_METRICS[role]) is not None and stats[ROLE_METRICS[role]] > threshold]


def strong_and_weak(lifetime: dict | None, level: int | None) -> tuple[list[str], list[str]]:
    """
    Mocne i słabe strony na tle graczy z tego samego przedziału poziomu: (mocne, słabe). Miara bez wartości
    jest pomijana. Gracz z ukrytym poziomem (None) nie ma z kim być porównany, więc dostaje dwie puste listy.
    """
    stats = role_stats(lifetime)
    strong, weak = [], []
    for metric, (low, high) in thresholds_for(SKILL_THRESHOLDS, level).items():
        value = stats.get(metric)
        if value is None:
            continue
        if value > high:
            strong.append(SKILL_NAMES[metric])
        elif value < low:
            weak.append(SKILL_NAMES[metric])
    return strong, weak
