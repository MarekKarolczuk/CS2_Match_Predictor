"""
Jeden wiersz cech dla meczu i wybranej mapy. Z tej funkcji korzysta budowa zbioru (mapa z głosowania)
i aplikacja (każda mapa z puli w fazie banów, potem mapa wybrana). Wynik meczu w ogóle tu nie trafia.
"""
from src.features.context_features import team_context_features
from src.features.history_features import team_history_features
from src.features.lifetime_features import team_lifetime_features
from src.features.lobby_features import difference_or_none, match_lobby_features, team_lobby_features
from src.features.profile_features import team_profile_features
from src.features.time_features import match_time_features, team_time_features


def team_features(team: list[dict], rating: float | None, histories: dict, contexts: dict, map_name: str, started_at: int) -> dict:
    """Cechy jednej drużyny ze wszystkich źródeł po kolei: lobby, historia, czas, profil, /history, kariera."""
    team_histories = [histories.get(p["player_id"], []) for p in team]
    team_contexts = [contexts.get(p["player_id"], []) for p in team]
    row = team_lobby_features(team, rating)
    row.update(team_history_features(team_histories, map_name, started_at))
    row.update(team_time_features(team_histories, started_at))
    row.update(team_profile_features(team, started_at))
    row.update(team_context_features(team_contexts, [p["skill_level"] for p in team]))
    row.update(team_lifetime_features(team, map_name))
    return row


def build_feature_row(lobby: dict, players: list[dict], histories: dict[str, list[dict]], contexts: dict[str, list[dict]], map_name: str) -> dict:
    """
    Buduje wiersz: cechy obu drużyn jako różnice faction1 - faction2 (końcówka _diff), do tego kolumny
    wspólne dla meczu (rating_avg, godzina, dzień tygodnia) i mapa.
    lobby:     f1_rating, f2_rating i started_at (w aplikacji przed startem: chwila pobrania)
    players:   dla każdego gracza player_id, team, skill_level i membership, z profilu country i activated_at, do tego lifetime sprzed meczu (brak klucza lub None = brak danych)
    histories: player_id -> gry z player_history sprzed meczu, od najnowszej (maks. 30)
    contexts:  player_id -> gry z /history sprzed meczu, od najnowszej (maks. 30, z ostatnich 28 dni)
    map_name:  mapa, dla której liczona jest szansa
    """
    row = {"map": map_name}
    row.update(match_lobby_features(lobby))
    row.update(match_time_features(lobby["started_at"]))
    teams = {}
    for side, prefix in (("faction1", "f1"), ("faction2", "f2")):
        team = [p for p in players if p["team"] == side]
        teams[side] = team_features(team, lobby[f"{prefix}_rating"], histories, contexts, map_name, lobby["started_at"])
    for name, value in teams["faction1"].items():
        row[f"{name}_diff"] = difference_or_none(value, teams["faction2"][name])
    return row
