import pytest

from galactic_conquest.GalacticConquest import (
    GameConfig,
    GameError,
    GalacticConquest,
    MAX_EVENT_CHANCE,
    MIN_EVENT_CHANCE,
    NORMAL_EVENT_CHANCE,
)


@pytest.mark.parametrize(
    ("chance", "roll", "should_fire"),
    (
        (MIN_EVENT_CHANCE, 0.149, True),
        (MIN_EVENT_CHANCE, 0.15, False),
        (NORMAL_EVENT_CHANCE, 0.179, True),
        (NORMAL_EVENT_CHANCE, 0.18, False),
        (MAX_EVENT_CHANCE, 0.209, True),
        (MAX_EVENT_CHANCE, 0.21, False),
    ),
)
def test_random_event_uses_configured_chance(monkeypatch, chance, roll, should_fire):
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=2, seed=7, event_chance=chance)
    , starting_planets=('A', 'B'))
    planet = next(planet for planet in game.planets.values() if planet.owner == 0)

    def choose(options):
        if isinstance(options[0], str):
            return "production_up"
        return planet

    monkeypatch.setattr(game.rng, "random", lambda: roll)
    monkeypatch.setattr(game.rng, "choice", choose)

    assert (game._random_event() is not None) is should_fire


@pytest.mark.parametrize("chance", (MIN_EVENT_CHANCE - 1, MAX_EVENT_CHANCE + 1, True))
def test_event_chance_rejects_values_outside_the_slider_range(chance):
    config = GameConfig(players=2, planets=4, event_chance=chance)

    with pytest.raises(GameError, match="event chance"):
        config.validate()


def test_event_chance_is_saved_and_defaults_to_normal_for_old_saves(tmp_path):
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=2, seed=7, event_chance=MAX_EVENT_CHANCE)
    , starting_planets=('A', 'B'))
    save_path = tmp_path / "event-chance.json"
    game.save(save_path)

    loaded = GalacticConquest.load(save_path)
    assert loaded.config.event_chance == MAX_EVENT_CHANCE

    payload = game.to_dict()
    payload["config"].pop("event_chance")
    restored_old_save = GalacticConquest.from_dict(payload)
    assert restored_old_save.config.event_chance == NORMAL_EVENT_CHANCE
