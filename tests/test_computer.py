import pytest

from galactic_conquest.GalacticConquest import (
    GameConfig,
    GalacticConquest,
    computer_turn,
)


@pytest.mark.parametrize(
    ("skill", "ships_sent"),
    [("low", 22), ("medium", 30), ("high", 35)],
)
def test_computer_skill_levels_issue_different_orders(skill, ships_sent):
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=7, events=False), starting_planets=('A', 'B'))

    orders = computer_turn(game, player_id=1, skill=skill)

    assert len(orders) == 1
    assert orders[0].owner == 1
    assert orders[0].ships == ships_sent


def test_computer_does_not_read_undiscovered_planet_strength():
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=9, events=False), starting_planets=('A', 'B'))
    changed = GalacticConquest.from_dict(game.to_dict())
    target_label = next(
        planet.label for planet in game.planets.values() if planet.owner is None
    )
    game.planet(target_label).ships = 1
    game.planet(target_label).kill_pct = 20
    changed.planet(target_label).ships = 1000
    changed.planet(target_label).kill_pct = 90

    original_order = computer_turn(game, player_id=1, skill="high")[0]
    changed_order = computer_turn(changed, player_id=1, skill="high")[0]

    assert (original_order.origin, original_order.destination, original_order.ships) == (
        changed_order.origin,
        changed_order.destination,
        changed_order.ships,
    )


def test_computer_skill_is_preserved_in_saves(tmp_path):
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=3), starting_planets=('A', 'B'))
    game.computer_players = {1: "high"}
    save_path = tmp_path / "computer-game.json"

    game.save(save_path)

    assert GalacticConquest.load(save_path).computer_players == {1: "high"}


def test_invalid_computer_skill_is_rejected_when_loading():
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=3), starting_planets=('A', 'B'))
    save_data = game.to_dict()
    save_data["computer_players"] = {"1": "impossible"}

    with pytest.raises(ValueError, match="computer-player"):
        GalacticConquest.from_dict(save_data)


def test_high_computer_sends_one_ship_to_known_empty_planet():
    game = GalacticConquest.new(GameConfig(players=2, planets=3, events=False),
                               starting_planets=('A', 'B'))
    game.planets['B'].ships = 11
    game.planets['C'].ships = 0
    game.discovered_planets[1].add('C')
    orders = computer_turn(game, 1, 'high')
    assert len(orders) == 1
    assert orders[0].destination == 'C'
    assert orders[0].ships == 1
