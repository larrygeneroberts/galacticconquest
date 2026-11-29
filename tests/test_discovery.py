from galactic_conquest.GalacticConquest import (
    Fleet,
    GameConfig,
    GalacticConquest,
    game_report,
    planet_table,
    render_map,
)


def test_planet_details_are_discovered_on_capture_and_saved(tmp_path):
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=7, events=False), starting_planets=('A', 'B'))
    home = next(planet for planet in game.planets.values() if planet.owner == 0)
    target = next(planet for planet in game.planets.values() if planet.owner is None)

    assert game.is_discovered(0, home.label)
    assert not game.is_discovered(0, target.label)
    row = next(
        line
        for line in planet_table(game, color=False, player_id=0).splitlines()
        if line.startswith(f"{target.label:<6}")
    )
    assert row.split()[1:5] == ["Unknown", "?", "?", "?"]
    map_rows = render_map(game, color=False, player_id=0).splitlines()
    assert map_rows[home.y + 1][home.x] == home.label
    assert map_rows[target.y + 1][target.x] == target.label.lower()

    legacy_save = game.to_dict()
    legacy_save.pop("discovered_planets")
    legacy_game = GalacticConquest.from_dict(legacy_save)
    assert legacy_game.is_discovered(0, home.label)
    assert not legacy_game.is_discovered(0, target.label)

    game.fleets.append(
        Fleet(
            owner=0,
            origin=home.label,
            destination=target.label,
            ships=1000,
            kill_pct=100,
            turns_left=1,
        )
    )
    game.resolve_round()

    assert target.owner == 0
    assert game.is_discovered(0, target.label)
    assert not game.is_discovered(1, target.label)

    save_path = tmp_path / "discovery.json"
    game.save(save_path)
    loaded_game = GalacticConquest.load(save_path)
    assert loaded_game.is_discovered(0, target.label)
    assert not loaded_game.is_discovered(1, target.label)


def test_final_report_lists_current_stats_for_all_discovered_planets_only():
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=2, seed=7, events=False)
    , starting_planets=('A', 'B'))
    known_neutral = next(
        planet for planet in game.planets.values() if planet.owner is None
    )
    unknown_neutral = next(
        planet
        for planet in game.planets.values()
        if planet.owner is None and planet is not known_neutral
    )
    known_neutral.ships = 23
    known_neutral.production = 4
    known_neutral.kill_pct = 57
    game.discovered_planets[1].add(known_neutral.label)

    report = game_report(game)

    assert "DISCOVERED PLANET STATUS" in report
    assert (
        f"{known_neutral.label:<6}  {'Neutral':<20}  "
        f"{23:>5,}  {4:>10,}  {57:>3}%"
    ) in report
    status_rows = report.split("DISCOVERED PLANET STATUS\n", 1)[1].splitlines()
    assert not any(
        row.startswith(f"{unknown_neutral.label:<6}  ") for row in status_rows
    )


def test_revolt_transfers_allegiance_and_discovery(monkeypatch):
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=2, seed=7, events=True)
    , starting_planets=('A', 'B'))
    planet = next(planet for planet in game.planets.values() if planet.owner == 0)
    planet.home = False
    planet.ships = 20

    def choose(options):
        if hasattr(options[0], "owner"):
            return planet
        if isinstance(options[0], str):
            return "revolt"
        return game.player(1)

    monkeypatch.setattr(game.rng, "random", lambda: 0.0)
    monkeypatch.setattr(game.rng, "choice", choose)

    message = game._random_event()

    assert planet.owner == 1
    assert not planet.home
    assert planet.ships == 10
    assert planet.label in game.discovered_planets[1]
    assert planet.label in game.discovered_planets[0]
    assert message is not None
    assert game.player(1).name in message
