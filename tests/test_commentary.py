import galactic_conquest.GalacticConquest as engine
from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest


def test_round_commentary_is_state_aware_and_does_not_change_game_rng(monkeypatch):
    class FixedSelector:
        def __init__(self, _seed):
            pass

        def randrange(self, stop):
            return 1 if stop == 4 else 0

        def choice(self, values):
            return values[0]

    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=5, seed=17, events=False)
    )
    rng_state = game.rng.getstate()
    monkeypatch.setattr(engine.random, "Random", FixedSelector)

    messages = game.resolve_round()
    updated_score = game.scores()[0]
    player = game.player(updated_score.player_id)

    assert messages[-1] == (
        f"Fleet register: {player.name} has {updated_score.ships_on_planets:,} "
        "ships stationed planetside."
    )
    assert game.rng.getstate() == rng_state


def test_turn_messages_setting_is_saved_and_old_saves_default_to_enabled():
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=5, seed=17, events=False)
    )
    game.config.turn_messages = False

    payload = game.to_dict()
    restored = GalacticConquest.from_dict(payload)
    assert not restored.config.turn_messages

    old_payload = dict(payload)
    old_payload["config"] = dict(payload["config"])
    old_payload["config"].pop("turn_messages")
    old_save = GalacticConquest.from_dict(old_payload)
    assert old_save.config.turn_messages


def test_disabling_turn_messages_omits_commentary_without_affecting_other_events():
    enabled = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=5, seed=17, events=True)
    )
    disabled = GalacticConquest.new(
        GameConfig(
            players=2,
            planets=4,
            turns=5,
            seed=17,
            events=True,
            turn_messages=False,
        )
    )

    enabled_messages = enabled.resolve_round()
    disabled_messages = disabled.resolve_round()

    assert enabled_messages[:-1] == disabled_messages
    assert enabled_messages[-1]
    assert enabled.rng.getstate() == disabled.rng.getstate()
