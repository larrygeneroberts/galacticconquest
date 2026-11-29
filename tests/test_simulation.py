"""Exercise complete campaigns and persistence across varied seeded galaxies."""

import pytest

from galactic_conquest.ai import computer_turn
from galactic_conquest.engine import COMPUTER_SKILLS, GameConfig, GalacticConquest


@pytest.mark.parametrize('seed', range(20))
def test_complete_campaign_preserves_invariants_and_save_replay(seed):
    game = GalacticConquest.new(GameConfig(
        players=2 + seed % 6, planets=10 + seed % 15,
        turns=4 + seed % 8, seed=seed,
    ))
    replay = GalacticConquest.from_dict(game.to_dict())
    for _ in range(100):
        if game.is_finished():
            break
        for current in (game, replay):
            if current.is_transit_phase():
                current.resolve_transit_round()
            else:
                for player in current.players:
                    computer_turn(current, player.id, COMPUTER_SKILLS[player.id % 3])
                current.resolve_round()
        assert game.to_dict() == replay.to_dict()
        assert all(type(p.ships) is int and p.ships >= 0 for p in game.planets.values())
        assert all(f.ships > 0 and f.turns_left > 0 for f in game.fleets)
        assert all(p.owner is None or p.label in game.discovered_planets[p.owner]
                   for p in game.planets.values())
        replay = GalacticConquest.from_dict(replay.to_dict())
    assert game.is_finished()
