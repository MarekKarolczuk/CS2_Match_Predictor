"""Testy ról oraz mocnych i słabych stron gracza: braki danych, minimum meczów, progi i przedziały poziomu."""
import pytest

from src.ml.player_roles import (ROLE_METRICS, ROLE_THRESHOLDS, SKILL_NAMES, SKILL_THRESHOLDS, player_roles,
                                 strong_and_weak)

ROUNDS = 3000
# Przeciętny gracz z poziomu 5: żadna miara nie przekracza progu.
AVERAGE = {"sniper_share": 0.10, "entry_rate": 0.19, "utility_damage_round": 3.6, "last_alive_rate": 0.06,
           "career_kr": 0.71, "career_adr": 78.0, "entry_success": 0.49}


def lifetime(rounds: int = ROUNDS, matches: int = 200, **style) -> dict:
    """Lifetime w postaci z lifetime_numbers. Argumenty style to wartości miar, np. sniper_share=0.4."""
    values = {**AVERAGE, **style}
    kills, entries = values["career_kr"] * rounds, values["entry_rate"] * rounds
    last_alive = values["last_alive_rate"] * rounds
    career = {"Matches": matches, "Total Rounds with extended stats": rounds,
              "Total Kills with extended stats": kills, "Total Damage": values["career_adr"] * rounds,
              "Total 1v1 Count": 0.5 * last_alive, "Total 1v1 Wins": 0.2 * last_alive,
              "Total 1v2 Count": 0.5 * last_alive, "Total 1v2 Wins": 0.1 * last_alive,
              "Total Entry Count": entries, "Total Entry Wins": values["entry_success"] * entries,
              "Total Utility Count": 0.33 * rounds,
              "Total Utility Damage": values["utility_damage_round"] * rounds,
              "Total Enemies Flashed": 0.25 * rounds, "Total Sniper Kills": values["sniper_share"] * kills}
    return {"career": career, "maps": {}}


def empty_lifetime() -> dict:
    """Lifetime gracza, dla którego API nie podało żadnej sumy."""
    return {"career": dict.fromkeys(lifetime()["career"]), "maps": {}}


@pytest.mark.parametrize("missing", [None, {}, empty_lifetime()])
def test_no_lifetime_gives_empty_lists(missing):
    """Testuje gracza bez danych (puste listy zamiast błędu, bo aplikacja dostaje wtedy lifetime = None)."""
    assert player_roles(missing, 5) == []
    assert strong_and_weak(missing, 5) == ([], [])


def test_average_player_has_nothing_to_show():
    """Testuje przeciętnego gracza (żaden próg nie jest przekroczony)."""
    assert player_roles(lifetime(), 5) == []
    assert strong_and_weak(lifetime(), 5) == ([], [])


@pytest.mark.parametrize("style, role", [
    ({"sniper_share": 0.40}, "Snajper"),
    ({"entry_rate": 0.30}, "Entry fragger"),
    ({"utility_damage_round": 8.0}, "Support"),
    ({"last_alive_rate": 0.10}, "Ostatni żywy"),
])
def test_one_high_metric_gives_its_role(style, role):
    """Testuje gracza, który wyróżnia się w jednej rzeczy."""
    assert player_roles(lifetime(**style), 5) == [role]


def test_player_can_have_many_roles():
    """Testuje kilka ról naraz (zwracane są wszystkie powyżej progu, a nie tylko najsilniejsza)."""
    # Arrange
    two = lifetime(sniper_share=0.40, utility_damage_round=8.0)
    all_roles = lifetime(sniper_share=0.40, entry_rate=0.30, utility_damage_round=8.0, last_alive_rate=0.10)

    # Act & Assert
    assert player_roles(two, 5) == ["Snajper", "Support"]
    assert player_roles(all_roles, 5) == list(ROLE_METRICS)


def test_lost_clutches_still_count():
    """Testuje, że Ostatni żywy zależy od liczby sytuacji 1v1 i 1v2, a nie od liczby wygranych."""
    # Arrange
    player = lifetime(last_alive_rate=0.10)
    player["career"].update({"Total 1v1 Wins": 0.0, "Total 1v2 Wins": 0.0})

    # Act & Assert
    assert player_roles(player, 5) == ["Ostatni żywy"]


@pytest.mark.parametrize("matches, rounds, shown", [(100, 2200, True), (99, 2200, False), (100, 2199, False)])
def test_minimum_matches_and_rounds(matches, rounds, shown):
    """Testuje minimum 100 meczów i 2200 rund (brak jednego z nich wystarcza, żeby nic nie pokazać)."""
    # Arrange
    player = lifetime(rounds, matches, sniper_share=0.9, career_adr=120.0)

    # Act & Assert
    assert player_roles(player, 5) == (["Snajper"] if shown else [])
    assert strong_and_weak(player, 5) == ((["ADR"], []) if shown else ([], []))


def test_role_depends_on_group():
    """Testuje próg zależny od grupy (ta sama gra daje rolę w jednej grupie, a w innej nie)."""
    # Arrange: wartość między progami Snajpera dla dwóch grup
    low, high = ROLE_THRESHOLDS[(10, 10)]["Snajper"], ROLE_THRESHOLDS[(1, 4)]["Snajper"]
    player = lifetime(sniper_share=(low + high) / 2)

    # Act & Assert
    assert player_roles(player, 10) == ["Snajper"]
    assert player_roles(player, 3) == []


def test_missing_sum_skips_only_its_role():
    """Testuje brak jednej sumy z API (odpada tylko rola, która z niej korzysta)."""
    # Arrange
    player = lifetime(sniper_share=0.40, last_alive_rate=0.10)
    player["career"]["Total 1v2 Count"] = None

    # Act & Assert
    assert player_roles(player, 5) == ["Snajper"]


def test_value_equal_to_threshold_is_not_enough():
    """Testuje granicę (próg trzeba przekroczyć, sama równość to jeszcze nie rola)."""
    # Arrange: suma podana wprost, żeby dzielenie dało dokładnie próg
    threshold = ROLE_THRESHOLDS[(5, 7)]["Support"]
    player = lifetime(rounds=4096, utility_damage_round=threshold)

    # Act & Assert
    assert player["career"]["Total Utility Damage"] / 4096 == threshold
    assert player_roles(player, 5) == []


@pytest.mark.parametrize("style, strong, weak", [
    ({"career_kr": 0.90}, ["K/R"], []),
    ({"career_adr": 60.0}, [], ["ADR"]),
    ({"entry_success": 0.60, "career_kr": 0.50}, ["skuteczność otwarć"], ["K/R"]),
    ({"career_kr": 0.90, "career_adr": 100.0, "entry_success": 0.60}, list(SKILL_NAMES.values()), []),
])
def test_strong_and_weak_sides(style, strong, weak):
    """Testuje mocne i słabe strony, także obie listy naraz."""
    assert strong_and_weak(lifetime(**style), 5) == (strong, weak)


def test_same_player_is_compared_with_own_level():
    """Testuje przedziały poziomu (to samo K/R jest mocne na poziomie 3, a ADR słabe na poziomie 10)."""
    # Arrange: K/R między mocnymi progami obu grup, ADR między słabymi
    low, high = SKILL_THRESHOLDS[(1, 4)], SKILL_THRESHOLDS[(10, 10)]
    player = lifetime(career_kr=(low["career_kr"][1] + high["career_kr"][1]) / 2,
                      career_adr=(low["career_adr"][0] + high["career_adr"][0]) / 2)

    # Act & Assert
    assert strong_and_weak(player, 3) == (["K/R"], [])
    assert strong_and_weak(player, 10) == ([], ["ADR"])


def test_every_level_has_one_band():
    """Testuje, że poziomy 1-10 mają po jednym przedziale, a słaby próg jest poniżej mocnego."""
    for level in range(1, 11):
        assert sum(low <= level <= high for low, high in ROLE_THRESHOLDS) == 1
    assert list(ROLE_THRESHOLDS) == list(SKILL_THRESHOLDS)
    assert all(list(roles) == list(ROLE_METRICS) for roles in ROLE_THRESHOLDS.values())
    for measures in SKILL_THRESHOLDS.values():
        assert list(measures) == list(SKILL_NAMES)
        assert all(low < high for low, high in measures.values())


def test_hidden_level_has_no_comparison():
    """Testuje gracza z ukrytym poziomem (nie ma grupy do porównania, więc nic nie jest pokazywane)."""
    player = lifetime(sniper_share=0.40, career_adr=120.0)
    assert strong_and_weak(player, None) == ([], [])
    assert player_roles(player, None) == []


def test_missing_metric_is_skipped():
    """Testuje miarę bez wartości (mniej niż 20 prób otwarcia to brak skuteczności, a nie słaba strona)."""
    # Arrange: 0,005 próby na rundę daje 15 prób w 3000 rund
    player = lifetime(entry_rate=0.005, entry_success=0.0, career_kr=0.90)

    # Act & Assert
    assert strong_and_weak(player, 5) == (["K/R"], [])
