"""
Cechy z profilu gracza (tabela players_cache): wiek konta, nowe konta i kraj.

Profil w bazie to stan z ostatniego pobrania, czyli już po meczu. Dlatego brane są z niego tylko
dwa pola, które wynik meczu nie mógł zmienić, czyli data założenia konta i kraj
Dwie grupy cech:
  - doświadczenie: średni wiek kont w drużynie i liczba nowych kont;
  - kraj: czy gracze są z jednego kraju, czyli czy łatwo im się dogadać.
"""
from collections import Counter

from src.features.history_features import mean_or_none

YEAR_SECONDS = 365.25 * 86400
NEW_ACCOUNT_DAYS = 90           # konto młodsze niż 90 dni to nowy gracz lub smurf (drugie konto)


def account_years(activated_at: int | None, started_at: int) -> float | None:
    """Ile lat przed meczem gracz założył konto FACEIT. None, jeśli daty nie ma lub jest po meczu."""
    if activated_at is None or activated_at > started_at:
        return None
    return (started_at - activated_at) / YEAR_SECONDS


def team_profile_features(team: list[dict], started_at: int) -> dict:
    """
    Wiek kont i kraj jednej drużyny. Gracz ma pola country i activated_at z profilu. Brak pola lub None
    oznacza, że profilu nie ma, i taki gracz nie wchodzi do liczenia.
    """
    ages = [account_years(p.get("activated_at"), started_at) for p in team]
    ages = [age for age in ages if age is not None]
    countries = Counter(p["country"].lower() for p in team if p.get("country"))
    return {
        "account_years": mean_or_none(ages),
        "new_accounts": sum(age * 365.25 < NEW_ACCOUNT_DAYS for age in ages) if ages else None,
        # największa grupa z jednego kraju (1-5) i liczba krajów, np. 3x PL + 2x DE -> 3 i 2
        "country_max": max(countries.values()) if countries else None,
        "country_count": len(countries) if countries else None,
    }
