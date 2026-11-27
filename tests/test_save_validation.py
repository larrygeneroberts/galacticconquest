import pytest

import galactic_conquest.GalacticConquest as engine
from galactic_conquest.GalacticConquest import GameConfig, GameError, GalacticConquest


@pytest.mark.parametrize(
    "mutate",
    (
        lambda payload: payload.pop("config"),
        lambda payload: payload["config"].__setitem__("players", "2"),
        lambda payload: payload["players"][0].__setitem__("id", True),
        lambda payload: payload["planets"][0].__setitem__("owner", True),
        lambda payload: payload.__setitem__("turn", "1"),
        lambda payload: payload.__setitem__("rng_state", None),
    ),
)
def test_malformed_save_data_is_reported_as_game_error(mutate):
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=2, seed=3)
    )
    payload = game.to_dict()
    mutate(payload)

    with pytest.raises(GameError):
        GalacticConquest.from_dict(payload)


def test_save_loader_rejects_non_object_json(tmp_path):
    save_path = tmp_path / "not-an-object.json"
    save_path.write_text("[]", encoding="utf-8")

    with pytest.raises(GameError, match="must contain an object"):
        GalacticConquest.load(save_path)


def test_save_loader_reports_invalid_text_encoding(tmp_path):
    save_path = tmp_path / "invalid-encoding.json"
    save_path.write_bytes(b"\xff")

    with pytest.raises(GameError, match="invalid save file"):
        GalacticConquest.load(save_path)


def test_new_game_rejects_control_characters_in_player_names():
    with pytest.raises(GameError, match="control characters"):
        GalacticConquest.new(
            GameConfig(players=2, planets=4),
            names=["Commander\x1b[31m", "Opponent"],
        )


def test_terminal_reports_save_errors_and_continues_turn(monkeypatch, capsys):
    game = GalacticConquest.new(GameConfig(players=2, planets=4, seed=3))
    commands = iter(("save /unwritable/save.json", "end"))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(commands))

    def fail_save(_game, _path):
        raise PermissionError("permission denied")

    monkeypatch.setattr(GalacticConquest, "save", fail_save)

    assert engine.take_player_turn(game, 0, color=False) is game
    assert "Cannot apply order: permission denied" in capsys.readouterr().out
