"""
Ustawienia zbioru w jednym miejscu. Jakie mecze w ogóle wchodzą do zbioru, jak grupować typy kont,
jak nazywają się kolumny i do jakich grup należą oraz które kolumny odpadły po analizie.
"""

# Tylko Europa inna specyfika kolejek i strefa czasowa (Europe/Warsaw).
# Gracze spoza Europy (np. z Mongolii, Rosji) bywają w europejskiej kolejce.
MAIN_QUEUES = {"Europe 5v5 Queue"}

# Siedem map z głosowania w zwykłej kolejce. Kolejność musi być stała
ACTIVE_MAP_POOL = ["de_ancient", "de_anubis", "de_cache", "de_dust2", "de_inferno", "de_mirage", "de_nuke"]


RARE_MAPS = ["de_vertigo"]
KNOWN_MAPS = ACTIVE_MAP_POOL + RARE_MAPS

# Typ konta z pokoju meczowego. Wartości spoza słownika (ow2_league_pass, csgo i każda nowa) liczą się jako "other". 
# Lobby pokazuje tylko pierwszą pozycję z listy subskrypcji gracza, więc token to
# gracz z super_match_token na początku listy, czasem też z Plus. Esea to subskrypcja ligi ESEA.
MEMBERSHIP_GROUPS = {
    "free": "free",
    "premium": "paid",
    "plus": "paid",
    "unlimited": "paid",
    "super_match_token": "token",
    "esea": "esea",
}

# Strefa Europe/Warsaw pasuje do większości graczy kolejki EU (m.in. z Europy Środkowej i Zachodniej),
# a dla graczy ze wschodu (np. z Rosji) to zwykle maks. ok. 2 h różnicy
LOCAL_TIMEZONE = "Europe/Warsaw"

# Okno gier z /history. Tracker pytał o historię bez parametru from, a wtedy API oddaje ostatni miesiąc.
# Aplikacja pyta z from = start meczu - 28 dni, więc trening też bierze tylko te 28 dni.
CONTEXT_DAYS = 28


# Nazwy kolumn drużyny liczonych w plikach z cechami. W zbiorze każda z nich to różnica faction1 - faction2
# z końcówką _diff. Kolumny z oknami gier (form10_kd, med30_adr itd.) powstają w history_features.py.
TIME_NAMES = ("hours_since", "games_3h", "games_24h", "games_7d", "night_share", "hour_offset")
FATIGUE_NAMES = ("session_games", "night_games_24h", "rest_before_session")
CONTEXT_NAMES = ("opp_level", "level_gap", "level_change", "strong_winrate")
CAREER_NAMES = ("career_kr", "career_adr", "career_matches", "career_winrate")
STYLE_NAMES = ("clutch_1v1", "clutch_1v2", "entry_success", "entry_rate_max", "utility_round","utility_damage_round", "flashed_round", "sniper_max")
MAP_CAREER_NAMES = ("map_life_winrate", "map_life_matches", "map_life_matches_min", "map_life_kr_rel","map_life_adr_rel", "map_life_share")


# Grupy kolumn z krótkim opisem, używane w notatnikach analiza_danych i wyniki_modelu.
GROUP_NAMES = {
    "lobby": "rating drużyn, poziomy i typy kont z pokoju meczowego",
    "poziomy": "rozrzut poziomów FACEIT w drużynie",
    "forma": "wygrane, K/D i ADR z 3, 5, 10, 20 i 30 gier, seria, ile gier mają gracze",
    "statystyki": "pozostałe statystyki gry (rundy, K/R, HS, MVP, asysty, multikille) w tych oknach",
    "forma_odporna": "mediana i średnia bez najlepszej i najgorszej gry (10 i 30 gier)",
    "rozrzut": "najlepszy i najsłabszy gracz, stabilność K/D i ADR",
    "wplyw": "jaką część wygranych rund drużyny gracz wygrał jako MVP",
    "mapa": "mapa meczu i gra na niej w ostatnich 30 grach",
    "mapa_kariera": "mapa meczu w całej karierze: wygrane, mecze, udział w karierze, gra na niej względem siebie",
    "kariera": "K/R, ADR, liczba meczów i wygrane z całej kariery",
    "styl": "clutche, entry, granaty, oślepienia i snajperka z całej kariery",
    "czas": "kiedy i ile gracze grali przed meczem",
    "pora": "godzina i dzień tygodnia meczu (wspólne)",
    "kontekst": "z kim gracze grali (history_context)",
    "party": "gracze, którzy grają razem (history_rosters)",
    "zmeczenie": "długa sesja, gry w nocy i przerwa przed sesją",
    "doswiadczenie": "wiek konta, nowe konta i to, jak dawno gracze grali tę mapę",
    "kraj": "gracze z jednego kraju w drużynie",
}


# Kolumny, które da się wypisać po nazwie
GROUP_COLUMNS = {
    "lobby": ("rating_avg", "rating", "level_avg", "level_min", "level_max", "hidden_level", "paid", "token", "esea"),
    "poziomy": ("level_std", "level_range"),
    "forma": ("streak", "hist_players", "hist_games"),
    "rozrzut": ("kd_std", "adr_std"),
    "wplyw": ("impact10", "impact30", "impact30_max"),
    "mapa": ("map", "map_games", "map_winrate", "map_kd", "map_adr", "map_rounds", "map_share"),
    "mapa_kariera": MAP_CAREER_NAMES,
    "kariera": CAREER_NAMES,
    "styl": STYLE_NAMES,
    "czas": TIME_NAMES,
    "pora": ("hour", "weekday"),
    "kontekst": CONTEXT_NAMES,
    "party": ("premade_pairs", "premade_size"),
    "zmeczenie": FATIGUE_NAMES,
    "doswiadczenie": ("account_years", "new_accounts", "map_days_since"),
    "kraj": ("country_max", "country_count"),
}


def group_of(column: str) -> str:
    """
    Zwraca grupę kolumny po nazwie, np. form10_kd_diff -> "forma", med30_adr_diff -> "forma_odporna".
    Kolumna bez grupy to ValueError, żeby nowa kolumna nie wpadła nigdzie po cichu.
    """
    name = column.removesuffix("_diff")
    for group, names in GROUP_COLUMNS.items():
        if name in names:
            return group
    if name.startswith(("med10_", "med30_", "trim10_", "trim30_")):
        return "forma_odporna"
    if name.startswith(("top30_", "low30_")):
        return "rozrzut"
    if name.startswith("form"):
        stat = name.split("_", 1)[1]
        return "forma" if stat in ("winrate", "kd", "adr") else "statystyki"
    raise ValueError(f"Kolumna {column} nie ma grupy. Dopisz ją w GROUP_COLUMNS.")


# Kolumny, których model nie dostaje: kolumna(powód usuniecia w notatniku)
DROPPED_COLUMNS: dict[str, str] = {
"level_range_diff": "dokładnie level_max_diff - level_min_diff",
"trim10_kd_diff": "prawie kopia form10_kd_diff (r = 0,933)",
"trim10_adr_diff": "prawie kopia form10_adr_diff (r = 0,970)",
"trim10_rounds_diff": "prawie kopia form10_rounds_diff (r = 0,962)",
"trim30_kd_diff": "prawie kopia form30_kd_diff (r = 0,957)",
"trim30_adr_diff": "prawie kopia form30_adr_diff (r = 0,975)",
"trim30_rounds_diff": "prawie kopia form30_rounds_diff (r = 0,956)",
}


