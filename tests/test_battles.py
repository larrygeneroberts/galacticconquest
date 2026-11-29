import galactic_conquest.GalacticConquest as engine

from galactic_conquest.GalacticConquest import (
    BattleStatistics,
    Fleet,
    GameConfig,
    GalacticConquest,
    game_report,
)


def _game_with_incoming_battle():
    game = GalacticConquest.new(
        GameConfig(players=2, planets=2, turns=5, seed=18, events=False)
    , starting_planets=('A', 'B'))
    source = next(planet for planet in game.planets.values() if planet.owner == 0)
    target = next(planet for planet in game.planets.values() if planet.owner == 1)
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
            turns_left=1,
        )
    ]
    return game, target


def test_recorded_battle_report_matches_real_combat_without_changing_outcome():
    unrecorded, unrecorded_target = _game_with_incoming_battle()
    recorded, recorded_target = _game_with_incoming_battle()

    unrecorded_messages = unrecorded.resolve_round()
    recorded_messages = recorded.resolve_round(record_battles=True)

    assert recorded_messages == unrecorded_messages
    assert recorded.rng.getstate() == unrecorded.rng.getstate()
    assert unrecorded_target.owner == recorded_target.owner == 0
    assert unrecorded_target.ships == recorded_target.ships == 10
    assert unrecorded.last_battles == []
    assert unrecorded.battle_statistics == recorded.battle_statistics
    assert recorded.battle_statistics[0] == BattleStatistics(
        battles_won=1,
        planets_captured=1,
    )
    assert recorded.battle_statistics[1] == BattleStatistics(
        battles_lost=1,
        ships_lost=1,
        planets_lost=1,
    )

    report = recorded.last_battles[0]
    assert report.planet == recorded_target.label
    assert report.attacker_won
    assert report.attackers_remaining == recorded_target.ships
    assert report.defenders_remaining == 0
    assert sum(exchange.attacker_losses for exchange in report.exchanges) == 0
    assert sum(exchange.defender_losses for exchange in report.exchanges) == 1


def test_battle_statistics_track_losses_and_survive_saves(tmp_path):
    game, target = _game_with_incoming_battle()
    fleet = game.fleets[0]
    fleet.ships = 1
    fleet.kill_pct = 0
    target.ships = 10
    target.kill_pct = 90

    game.resolve_round()

    assert target.owner == 1
    assert game.battle_statistics[0] == BattleStatistics(
        battles_lost=1,
        ships_lost=1,
    )
    assert game.battle_statistics[1] == BattleStatistics(battles_won=1)

    save_path = tmp_path / "battle-stats.json"
    game.save(save_path)
    loaded = GalacticConquest.load(save_path)
    assert loaded.battle_statistics == game.battle_statistics


def test_old_saves_default_battle_statistics_and_final_report_lists_rankings():
    game, _ = _game_with_incoming_battle()
    game.battle_statistics[0] = BattleStatistics(
        battles_won=2,
        ships_lost=7,
        planets_captured=3,
    )
    payload = game.to_dict()
    payload.pop("battle_statistics")

    restored = GalacticConquest.from_dict(payload)

    assert restored.battle_statistics == {
        0: BattleStatistics(),
        1: BattleStatistics(),
    }
    report = game_report(game)
    assert "WINNER:" in report
    assert "Strategy snapshot:" in report
    assert "Battles: 2 wins / 0 losses" in report
    assert "planets captured/lost: 3/0" in report


def test_terminal_play_warns_with_two_turns_left_and_prints_final_report(
    monkeypatch, capsys
):
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=2, seed=18, events=False)
    , starting_planets=('A', 'B'))
    monkeypatch.setattr(engine, "take_player_turn", lambda current, _player, _color: current)

    assert engine.play(game, color=False) == 0

    output = capsys.readouterr().out
    assert output.count("WARNING: Only 2 turns remain.") == 1
    assert "FINAL TURN." in output
    assert "GALACTIC CONQUEST — FINAL RESULTS" in output
    assert "Runner-up:" in output
