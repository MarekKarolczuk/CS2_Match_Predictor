"""
Czytelne nazwy kolumn do aplikacji, konsoli i notatnika wyników. 
Słownik obejmuje kolumny, które najczęściej są wśród powodów szansy. Pozostałe kolumny zostają pod swoją nazwą.
"""

LABELS = {
    "opp_level_diff": "poziom rywali w ostatnich grach",
    "form30_kd_diff": "K/D z 30 ostatnich gier",
    "form20_adr_diff": "ADR z 20 ostatnich gier",
    "map_life_share_diff": "procent ich meczów na tej mapie (cała kariera)",
    "form30_winrate_diff": "wygrane z 30 ostatnich gier",
    "career_winrate_diff": "wygrane w całej karierze",
    "form3_kd_diff": "K/D z 3 ostatnich gier",
    "utility_damage_round_diff": "obrażenia z granatów na rundę",
    "rating_diff": "rating drużyny (ELO)",
    "form3_adr_diff": "ADR z 3 ostatnich gier",
    "utility_round_diff": "granaty rzucone na rundę",
    "paid_diff": "płatne konta w drużynie",
    "map_life_adr_rel_diff": "ADR na tej mapie wobec własnej średniej",
    "form3_winrate_diff": "wygrane z 3 ostatnich gier",
    "form30_adr_diff": "ADR z 30 ostatnich gier",
    "kd_std_diff": "nierówna gra (rozrzut K/D)",
    "low30_winrate_diff": "najniższy odsetek wygranych w drużynie",
    "account_years_diff": "wiek kont",
    "games_24h_diff": "gry w ostatnich 24 h",
    "map_life_matches_min_diff": "mecze na tej mapie (najmniej obyty gracz)",
    "flashed_round_diff": "oślepieni rywale na rundę",
    "map_life_winrate_diff": "wygrane na tej mapie (kariera)",
    "session_games_diff": "gry w obecnej sesji",
    "new_accounts_diff": "nowe konta (poniżej 90 dni)",
    "hist_players_diff": "gracze z historią gier",
    "map_adr_diff": "ADR na tej mapie (ostatnie gry)",
    "map_life_matches_diff": "liczba meczów na tej mapie (cała kariera)",
    "hours_since_diff": "przerwa od ostatniej gry",
    "top30_multi_diff": "najwięcej multikilli w drużynie",
    "low30_hs_diff": "najniższy HS% w drużynie",
    "form5_kd_diff": "K/D z 5 ostatnich gier",
    "form10_kd_diff": "K/D z 10 ostatnich gier",
    "form20_kd_diff": "K/D z 20 ostatnich gier",
    "form20_winrate_diff": "wygrane z 20 ostatnich gier",
    "med30_adr_diff": "typowy ADR z 30 ostatnich gier (mediana)",
    "clutch_1v1_diff": "wygrane sytuacje 1 na 1",
    "form10_adr_diff": "ADR z 10 ostatnich gier",
    "form5_adr_diff": "ADR z 5 ostatnich gier",
    "form5_kr_diff": "zabójstwa na rundę z 5 ostatnich gier",
    "med30_kd_diff": "typowe K/D z 30 ostatnich gier (mediana)",

}


def label(column: str) -> str:
    """Nazwa do pokazania. Kolumna spoza słownika zostaje jak jest, tylko bez końcówki _diff."""
    return LABELS.get(column, column.removesuffix("_diff"))
