"""
Cechy z pokoju meczowego, czyli to, co widać w lobby, zanim mecz się zacznie: rating drużyn,
poziomy FACEIT graczy, typy ich kont. Te same dane są w bazie (collected_matches, match_rosters) 
i w odpowiedzi API dla meczu, więc plik działa tak samo przy budowie zbioru i w aplikacji.

Dwie grupy cech:
  - lobby: rating drużyny (średnie ELO z pokoju meczowego), średni, najniższy i najwyższy poziom,
    liczba graczy z ukrytym poziomem, z subskrypcją premium, tokenem i subskrypcją ESEA, a do tego średni rating obu drużyn, wspólny dla całego meczu  
  - poziomy: rozrzut poziomów w drużynie, bo sama średnia nie odróżnia równej drużyny od nierównej.
"""
from statistics import mean, pstdev

from src.features.dataset_settings import MEMBERSHIP_GROUPS


def difference_or_none(a: float | None, b: float | None) -> float | None:
    """Zwraca a - b lub None, jeśli którejś wartości brakuje."""
    return a - b if a is not None and b is not None else None


def match_lobby_features(lobby: dict) -> dict:
    """
    Zwraca średni rating obu drużyn (rating_avg). Jest wspólny dla meczu, więc mówi o poziomie
    całego lobby (np. 1200 vs 2500), a nie o tym, kto jest faworytem.
    """
    ratings = [lobby["f1_rating"], lobby["f2_rating"]]
    return {"rating_avg": mean(ratings) if None not in ratings else None}


def team_lobby_features(players: list[dict], rating: float | None) -> dict:
    """
    Liczy cechy jednej drużyny ze składu w lobby. Gracz to słownik z polami skill_level i membership,
    a rating to średnie ELO drużyny podane w pokoju meczowym.
    """
    levels = [p["skill_level"] for p in players if p["skill_level"] is not None]
    groups = [MEMBERSHIP_GROUPS.get(p["membership"], "other") for p in players]
    spread = len(levels) >= 2
    return {
        "rating": rating,
        "level_avg": round(mean(levels), 2) if levels else None,
        "level_min": min(levels) if levels else None,
        "level_max": max(levels) if levels else None,
        # poziomy 3, 5, 5, 5, 7 i 5, 5, 5, 5, 5 mają tę samą średnią, a to zupełnie inne drużyny
        "level_std": round(pstdev(levels), 3) if spread else None,
        "level_range": max(levels) - min(levels) if spread else None,
        # ukryty poziom (None) w lobby to zwykle gracz, który jest jeszcze w kalibracji
        "hidden_level": sum(p["skill_level"] is None for p in players),
        "paid": groups.count("paid"),
        "token": groups.count("token"),
        "esea": groups.count("esea"),
    }
