from galactic_conquest.engine import GameConfig, GalacticConquest


def test_random_starting_planets_are_distinct_balanced_and_repeatable():
    layouts = set()
    for seed in range(12):
        config = GameConfig(players=3, planets=20, seed=seed)
        game = GalacticConquest.new(config)
        homes = [next(p for p in game.planets.values() if p.owner == player.id)
                 for player in game.players]
        labels = tuple(p.label for p in homes)
        layouts.add(labels)
        assert len(set(labels)) == 3
        assert all((p.ships, p.production, p.kill_pct, p.home) == (45, 5, 55, True)
                   for p in homes)
        assert all(game.discovered_planets[i] == {p.label} for i, p in enumerate(homes))
        repeated = GalacticConquest.new(config)
        assert game.to_dict() == repeated.to_dict()
    assert len(layouts) > 1
    assert any(set(labels) != {'A', 'B', 'C'} for labels in layouts)


def test_web_creation_uses_random_homes_without_scenario_overrides():
    import pytest
    pytest.importorskip('flask')
    from galactic_conquest.web import create_app
    app = create_app(access_code='')
    app.config.update(CREATION_RATE_LIMIT=20, MAX_ROOMS_PER_CLIENT=20)
    client = app.test_client()
    layouts = set()
    for _ in range(12):
        response = client.post('/api/games', json={'players': 2, 'planets': 20})
        assert response.status_code == 201
        planets = response.get_json()['state']['planets']
        homes = tuple(next(p['label'] for p in planets if p['ownerId'] == owner)
                      for owner in (0, 1))
        assert homes[0] != homes[1]
        layouts.add(homes)
    assert len(layouts) > 1


def test_web_ownership_is_public_for_every_seat_and_phase():
    import pytest
    pytest.importorskip('flask')
    from galactic_conquest.engine import Fleet
    from galactic_conquest.web import create_app
    app = create_app(access_code='')
    client = app.test_client()
    created = client.post('/api/games', json={
        'players': 3, 'planets': 10, 'events': False,
        'playMode': 'multiple_devices',
    }).get_json()
    code = created['code']
    headers = {'X-Game-Code': code}
    tokens = {}
    for player_id in (0, 1, 2):
        response = client.post('/api/game/player', headers=headers,
                           json={'playerId': player_id, 'name': f'Captain {player_id}'})
        assert response.status_code == 200
        tokens[player_id] = response.get_json()['seatToken']
    game = app.config['WEB_GAMES'][code].engine
    target = next(p for p in game.planets.values() if p.owner is None)
    origin = next(p.label for p in game.planets.values() if p.owner == 1)
    game._resolve_arrival(Fleet(1, origin, target.label, 1000, 100, 1))
    for phase in ('playing', 'transit', 'finished'):
        if phase == 'transit':
            game.turn = game.config.turns + 1
            game.fleets = [Fleet(1, origin, target.label, 1, 55, 2)]
        elif phase == 'finished':
            game.fleets = []
        for viewer in (None, 0, 1, 2):
            headers = {'X-Game-Code': code}
            if viewer is not None:
                headers['X-Player-ID'] = str(viewer)
                headers['X-Seat-Token'] = tokens[viewer]
            state = client.get('/api/game', headers=headers).get_json()
            assert state['status'] == phase
            for planet in state['planets']:
                expected = game.planets[planet['label']].owner
                assert planet['ownerId'] == expected
                assert planet['ownerColor'] == (None if expected is None else game.player(expected).color)
