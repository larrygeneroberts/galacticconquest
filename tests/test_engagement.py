import pytest

from galactic_conquest.engine import Fleet, GameConfig, GalacticConquest
from galactic_conquest.web import create_app


def room(client, **options):
    created = client.post('/api/games', json={
        'players': 3, 'planets': 12, 'turns': 5, 'events': False,
        'playMode': 'multiple_devices', **options,
    })
    assert created.status_code == 201, created.get_json()
    created = created.get_json()
    headers = {'X-Game-Code': created['code']}
    seats = {}
    for player in created['state']['players']:
        if player['computerSkill']: continue
        claim = client.post('/api/game/player', headers=headers,
            json={'playerId': player['id'], 'name': f"Captain {player['id']}"})
        assert claim.status_code == 200, claim.get_json()
        seats[player['id']] = dict(headers, **{'X-Player-ID': str(player['id']),
                                               'X-Seat-Token': claim.get_json()['seatToken']})
    return created, headers, seats


def state(client, headers):
    response = client.get('/api/game', headers=headers)
    assert response.status_code == 200
    return response.get_json()


def test_persistent_room_recovers_identity_turn_and_messages(tmp_path):
    path = tmp_path / 'games.sqlite3'
    first_app = create_app(access_code='', storage_path=path)
    first = first_app.test_client()
    created, public, seats = room(first)
    first.post('/api/game/chat', headers=seats[0], json={'message': 'Private plan', 'audience': '1'})
    first.post('/api/game/end-turn', headers=seats[0])
    before = state(first, seats[1])
    restored_app = create_app(access_code='', storage_path=path)
    restored = restored_app.test_client()
    after = state(restored, seats[1])
    assert after == before
    assert restored.post('/api/games/join', json={'identifier': created['code']}).status_code == 200
    assert not state(restored, seats[2])['chat']
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('policy,expected_player,fleet_count', [('pause', 0, 0), ('skip', 1, 0), ('computer', 1, 1)])
def test_deadline_policy_is_applied_on_next_request(policy, expected_player, fleet_count):
    app = create_app(access_code='')
    client = app.test_client()
    created, public, seats = room(client, turnSeconds=60, absentPolicy=policy)
    session = app.config['WEB_GAMES'][created['code']]
    session.turn_started_at -= 61
    result = state(client, seats[0])
    assert result['activePlayerId'] == expected_player
    assert len(session.engine.fleets) == fleet_count
    # Polling again cannot advance another turn immediately.
    assert state(client, seats[0])['activePlayerId'] == expected_player


def test_private_reports_replay_and_rematch():
    app = create_app(access_code='')
    client = app.test_client()
    created, public, seats = room(client, turns=1)
    game = app.config['WEB_GAMES'][created['code']].engine
    source = next(p for p in game.planets.values() if p.owner == 0)
    target = next(p for p in game.planets.values() if p.owner == 1)
    target.ships, target.kill_pct, target.home, target.production = 1, 0, False, 0
    game.fleets.append(Fleet(0, source.label, target.label, 100, 100, 1))
    assert client.post('/api/game/rematch', headers=seats[0]).status_code == 409
    for player in (0, 1, 2):
        assert client.post('/api/game/end-turn', headers=seats[player]).status_code == 200
    final = state(client, seats[0])
    assert final['status'] == 'finished'
    assert final['reports'][0]['battles'][0]['won']
    assert 'First conquest' in final['achievements']
    assert state(client, seats[1])['reports'][0]['battles'][0]['won'] is False
    assert not state(client, seats[2])['reports'][0]['battles']
    assert state(client, public)['reports'] == []
    assert len(final['replay']) == 2
    assert all(set(p) == {'label', 'ownerId'} for frame in final['replay'] for p in frame['planets'])
    first = client.post('/api/game/rematch', headers=seats[0]).get_json()
    second = client.post('/api/game/rematch', headers=seats[1]).get_json()
    assert first['code'] == second['code'] != created['code']
    new_headers = {**seats[1], 'X-Game-Code': second['code'], 'X-Seat-Token': second['seatToken']}
    result = state(client, new_headers)
    assert result['viewerPlayerId'] == 1 and result['turn'] == 1
    assert result['status'] == 'playing' and not result['reports']


def test_upgrade_cost_caps_and_turn_permissions():
    app = create_app(access_code='')
    client = app.test_client()
    created, public, seats = room(client)
    game = app.config['WEB_GAMES'][created['code']].engine
    home = next(p for p in game.planets.values() if p.owner == 0)
    request = {'planet': home.label, 'kind': 'production'}
    assert client.post('/api/game/upgrade', headers=seats[1], json=request).status_code == 409
    assert client.post('/api/game/upgrade', headers=public, json=request).status_code == 409
    assert client.post('/api/game/upgrade', headers=seats[0], json=request).status_code == 200
    assert home.ships == 25 and home.production == 6
    home.production = 12
    assert client.post('/api/game/upgrade', headers=seats[0], json=request).status_code == 409
    assert home.ships == 25
    request['kind'] = 'defense'
    assert client.post('/api/game/upgrade', headers=seats[0], json=request).status_code == 200
    assert home.kill_pct == 60 and home.ships == 5
    assert client.post('/api/game/upgrade', headers=seats[0], json=request).status_code == 409


def test_teams_share_intel_and_private_chat_audience_does_not_expand_later():
    app = create_app(access_code='')
    client = app.test_client()
    created, public, seats = room(client, players=4, teams=[0, 0, 2, 3])
    game = app.config['WEB_GAMES'][created['code']].engine
    ally_home = next(p for p in game.planets.values() if p.owner == 1)
    assert next(p for p in state(client, seats[0])['planets'] if p['label'] == ally_home.label)['known']
    source = next(p for p in game.planets.values() if p.owner == 0)
    before = ally_home.ships
    game._resolve_arrival(Fleet(0, source.label, ally_home.label, 5, 55, 1))
    assert ally_home.owner == 1 and ally_home.ships == before + 5
    client.post('/api/game/chat', headers=seats[0], json={'message': 'Old team secret', 'audience': 'team'})
    assert len(state(client, seats[1])['chat']) == 1
    assert not state(client, seats[2])['chat']
    assert client.post('/api/game/alliance', headers=seats[0], json={'playerId': 2}).status_code == 200
    assert not game.allied(0, 2)
    assert client.post('/api/game/alliance', headers=seats[2], json={'playerId': 0}).status_code == 200
    assert game.allied(0, 2)
    assert not state(client, seats[2])['chat']
    client.post('/api/game/chat', headers=seats[0], json={'message': 'New team secret', 'audience': 'team'})
    assert len(state(client, seats[2])['chat']) == 1
    assert not state(client, seats[3])['chat']
    assert client.post('/api/game/alliance', headers=seats[0], json={'playerId': 3}).status_code == 409


def test_weekly_challenge_uses_fixed_rules_and_seed():
    app = create_app(access_code='')
    client = app.test_client()
    first, _, _ = room(client, weeklyChallenge=True, players=7, events=True, turns=999)
    second, _, _ = room(client, weeklyChallenge=True)
    games = app.config['WEB_GAMES']
    one, two = games[first['code']].engine, games[second['code']].engine
    assert one.config == two.config
    assert one.config.players == 2 and one.config.turns == 20 and not one.config.events
    assert [(p.x, p.y, p.owner) for p in one.planets.values()] == [(p.x, p.y, p.owner) for p in two.planets.values()]
    one.turn = 21
    scores = client.get('/api/challenges').get_json()
    assert scores['week'] == first['state']['settings']['challenge']
    assert len(scores['leaderboard']) == 1
    assert client.get('/api/metrics').get_json()['completed'] == 1


@pytest.mark.parametrize('victory', ['majority', 'domination'])
def test_victory_conditions_and_team_winner_survive_save(victory):
    game = GalacticConquest.new(GameConfig(players=3, planets=6, teams=[0, 0, 2], victory=victory))
    if victory == 'majority':
        for p in list(game.planets.values())[:4]: p.owner = 0
    else:
        for p in game.planets.values(): p.owner = 0
    assert game.is_finished() and game.winning_team() == 0
    restored = GalacticConquest.from_dict(game.to_dict())
    assert restored.is_finished() and restored.winning_team() == 0


@pytest.mark.parametrize('settings', [
    {'teams': [0]}, {'teams': [0, 0, 0]}, {'teams': [False, 1, 2]},
    {'layout': []}, {'victory': 'instant'}, {'turnSeconds': True},
    {'turnSeconds': 12}, {'absentPolicy': []}, {'weeklyChallenge': 1},
])
def test_invalid_experimental_settings_are_rejected(settings):
    client = create_app(access_code='').test_client()
    response = client.post('/api/games', json={'players': 3, **settings})
    assert response.status_code == 400


@pytest.mark.parametrize('skill', ['low', 'medium', 'high'])
def test_computers_never_target_allied_planets(skill):
    from galactic_conquest.ai import computer_turn
    game = GalacticConquest.new(GameConfig(players=3, planets=8, teams=[0, 0, 2], seed=5))
    orders = computer_turn(game, 0, skill)
    assert orders
    assert all(not game.allied(game.planet(order.destination).owner, 0) for order in orders)


def test_private_features_require_reserved_seat_and_chat_has_strict_recipients():
    client = create_app(access_code='').test_client()
    _, public, seats = room(client)
    assert client.post('/api/game/chat', headers=public,
                       json={'message': 'hello', 'audience': 'everyone'}).status_code == 403
    assert client.post('/api/game/chat', headers=seats[0],
                       json={'message': 'hello', 'audience': '99'}).status_code == 400
    assert client.post('/api/game/rematch', headers=public).status_code == 409
    assert client.get('/api/challenges?week=not-a-week').status_code == 400


def test_archived_challenge_leaderboard_uses_best_score_for_each_name():
    app = create_app(access_code='')
    client = app.test_client()
    first, _, _ = room(client, weeklyChallenge=True)
    second, _, _ = room(client, weeklyChallenge=True)
    one, two = app.config['WEB_GAMES'][first['code']], app.config['WEB_GAMES'][second['code']]
    for session in (one, two):
        session.settings['challenge'] = '2025-W01'
        session.engine.turn = 21
    two.engine.planets[next(p.label for p in two.engine.planets.values() if p.owner == 0)].ships += 20
    rows = client.get('/api/challenges?week=2025-W01').get_json()
    assert rows['week'] == '2025-W01'
    assert len(rows['leaderboard']) == 1
    assert rows['leaderboard'][0]['score'] == next(s.value for s in two.engine.scores() if s.player_id == 0)


def test_expiration_deletes_persisted_room_and_releases_its_name(tmp_path):
    from galactic_conquest.web import GAME_TTL_SECONDS
    path = tmp_path / 'games.sqlite3'
    app = create_app(access_code='', storage_path=path)
    client = app.test_client()
    created = client.post('/api/games', json={'name': 'Reusable'}).get_json()
    app.config['WEB_GAMES'][created['code']].last_access -= GAME_TTL_SECONDS + 1
    # Persist the deliberately aged test snapshot before simulating restart.
    app.config['WEB_GAMES'].sync()
    restored = create_app(access_code='', storage_path=path).test_client()
    assert restored.post('/api/games/join', json={'identifier': 'Reusable'}).status_code == 404
    assert restored.post('/api/games', json={'name': 'Reusable'}).status_code == 201
    assert created['code'] not in create_app(access_code='', storage_path=path).config['WEB_GAMES']


def test_player_can_rename_own_seat_outside_their_turn_and_after_restart(tmp_path):
    path = tmp_path / 'rename.sqlite3'
    app = create_app(access_code='', storage_path=path)
    client = app.test_client()
    created, public, seats = room(client, name='Named campaign')
    renamed = client.post('/api/game/rename', headers=seats[1], json={'name': '  New Captain  '})
    assert renamed.status_code == 200
    assert renamed.get_json()['viewerPlayerId'] == 1
    assert renamed.get_json()['activePlayerId'] == 0
    assert renamed.get_json()['empire']['name'] == 'New Captain'
    duplicate = client.post('/api/game/rename', headers=seats[1], json={'name': 'CAPTAIN 0'})
    assert duplicate.status_code == 409
    restored = create_app(access_code='', storage_path=path).test_client()
    assert state(restored, seats[1])['empire']['name'] == 'New Captain'
    for identifier in (created['code'], ' NAMED CAMPAIGN '):
        joined = restored.post('/api/games/join', json={'identifier': identifier})
        assert joined.get_json()['code'] == created['code']
    assert state(restored, public)['viewerPlayerId'] is None


def test_lobby_rename_preserves_reservation_and_auto_start_readiness():
    client = create_app(access_code='').test_client()
    created = client.post('/api/games', json={'playMode': 'multiple_devices'}).get_json()
    public = {'X-Game-Code': created['code']}
    claim = client.post('/api/game/player', headers=public, json={'playerId': 0, 'name': 'Alice'}).get_json()
    own = {**public, 'X-Player-ID': '0', 'X-Seat-Token': claim['seatToken']}
    result = client.post('/api/game/rename', headers=own, json={'name': 'Captain Alice'}).get_json()
    assert result['status'] == 'lobby'
    assert result['players'][0]['ready'] and result['players'][0]['name'] == 'Captain Alice'
    assert not result['players'][1]['ready']
    client.post('/api/game/player', headers=public, json={'playerId': 1, 'name': 'Bob'})
    assert state(client, own)['status'] == 'playing'


@pytest.mark.parametrize('payload', [{}, {'name': None}, {'name': []}, {'name': ''},
    {'name': ' '}, {'name': 'x'*21}, {'name': 'bad\nname'}, {'name': 'Alice', 'playerId': 0}])
def test_invalid_rename_requests_do_not_change_names(payload):
    client = create_app(access_code='').test_client()
    _, _, seats = room(client)
    response = client.post('/api/game/rename', headers=seats[1], json=payload)
    assert response.status_code == 400
    assert state(client, seats[1])['empire']['name'] == 'Captain 1'


def test_rename_requires_matching_seat_credential():
    client = create_app(access_code='').test_client()
    _, public, seats = room(client)
    for headers in (public, {**public, 'X-Player-ID': '1'}, {**seats[0], 'X-Player-ID': '1'}):
        response = client.post('/api/game/rename', headers=headers, json={'name': 'Impostor'})
        assert response.status_code == 403
    assert state(client, seats[1])['empire']['name'] == 'Captain 1'


def test_rematch_can_be_joined_using_its_displayed_name():
    client = create_app(access_code='').test_client()
    _, _, seats = room(client, turns=1)
    for player_id in (0, 1, 2): client.post('/api/game/end-turn', headers=seats[player_id])
    rematch = client.post('/api/game/rematch', headers=seats[0]).get_json()
    current = state(client, {'X-Game-Code': rematch['code']})
    joined = client.post('/api/games/join', json={'identifier': current['name'].upper()})
    assert joined.status_code == 200
    assert joined.get_json()['code'] == rematch['code']
