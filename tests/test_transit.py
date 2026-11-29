import pytest

import galactic_conquest.GalacticConquest as engine
from galactic_conquest.GalacticConquest import Fleet, GameConfig, GalacticConquest, GameError


def _game_with_long_fleet():
    game = GalacticConquest.new(
        GameConfig(players=2, planets=3, turns=1, seed=29, events=True)
    , starting_planets=('A', 'B'))
    source = next(planet for planet in game.planets.values() if planet.owner == 0)
    target = next(planet for planet in game.planets.values() if planet.owner is None)
    target.ships = 1
    target.production = 0
    target.kill_pct = 0
    target.home = False
    game.fleets = [
        Fleet(
            owner=0,
            origin=source.label,
            destination=target.label,
            ships=10,
            kill_pct=100,
            turns_left=3,
        )
    ]
    return game, target


def test_fleets_arrive_in_nonplayable_rounds_with_production_but_no_events():
    game, target = _game_with_long_fleet()

    game.resolve_round()

    assert game.turn == 2
    assert game.fleets[0].turns_left == 2
    assert game.is_transit_phase()
    assert not game.is_finished()
    with pytest.raises(GameError, match="player turns are over"):
        game.issue_order(0, game.fleets[0].origin, target.label, 1)

    saved = GalacticConquest.from_dict(game.to_dict())
    assert saved.is_transit_phase()
    ships_before_transit = {
        label: planet.ships for label, planet in saved.planets.items()
    }
    transit_production = {
        label: planet.production if planet.owner is not None else 0
        for label, planet in saved.planets.items()
    }
    rng_before_transit = saved.rng.getstate()

    saved.resolve_transit_round()

    assert saved.fleets[0].turns_left == 1
    assert saved.turn == 3
    assert {
        label: planet.ships for label, planet in saved.planets.items()
    } == {
        label: ships_before_transit[label] + transit_production[label]
        for label in saved.planets
    }
    assert saved.rng.getstate() == rng_before_transit

    saved.resolve_transit_round()

    assert not saved.fleets
    assert target.label in saved.planets
    assert saved.planet(target.label).owner == 0
    assert saved.is_finished()


def test_terminal_play_displays_autonomous_fleet_rounds(monkeypatch, capsys):
    game, _ = _game_with_long_fleet()
    monkeypatch.setattr(
        engine,
        "take_player_turn",
        lambda current, _player, _color: current,
    )

    assert engine.play(game, color=False) == 0

    output = capsys.readouterr().out
    assert "remaining fleets continue automatically" in output
    assert "Transit-only round 1" in output
    assert "Transit-only round 2" in output
    assert "No ships are in transit." in output
