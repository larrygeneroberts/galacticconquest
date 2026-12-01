"""Regression coverage for authentication, resource limits, and hostile saves."""
import subprocess
import sys

import pytest

from galactic_conquest.web import create_app
from galactic_conquest.engine import Fleet, GameConfig, GameError, GalacticConquest


def create(client, **options):
    response = client.post('/api/games', json={'playMode': 'shared_screen', **options})
    assert response.status_code == 201, response.get_json()
    data = response.get_json()
    return data, {'X-Game-Code': data['code'], 'X-Host-Token': data['hostToken']}


def test_shared_screen_requires_host_for_private_intel_and_impersonation():
    app = create_app(access_code='')
    app.testing = True
    owner = app.test_client()
    data, host = create(owner, name='Private room')
    assert owner.post('/api/game/chat', headers={**host, 'X-Player-ID':'0'},
        json={'message':'Private message', 'audience':'1'}).status_code == 200
    visitor = app.test_client()
    joined = visitor.post('/api/games/join', json={'identifier':'Private room'}).get_json()
    for credentials in ({}, {'X-Player-ID':'1'}, {'X-Player-ID':'1', 'X-Host-Token':'wrong'}):
        public = {'X-Game-Code':joined['code'], **credentials}
        state = visitor.get('/api/game', headers=public).get_json()
        assert state['viewerPlayerId'] is None
        assert state['empire'] is None and state['chat'] == [] and state['reports'] == []
        assert not any(p['known'] for p in state['planets'])
        assert visitor.post('/api/game/rename', headers=public, json={'name':'Impostor'}).status_code == 403
        assert visitor.post('/api/game/chat', headers=public, json={'message':'Impostor', 'audience':'everyone'}).status_code == 403
        assert visitor.post('/api/game/end-turn', headers=public).status_code == 409
    own = owner.get('/api/game', headers={**host, 'X-Player-ID':'1'}).get_json()
    assert len(own['chat']) == 1
    assert owner.post('/api/game/end-turn', headers=host).status_code == 200
    assert owner.get('/api/game', headers=host).get_json()['viewerPlayerId'] == 1


def test_shared_screen_transit_cannot_be_advanced_by_visitors():
    app = create_app(access_code='')
    client = app.test_client()
    data, host = create(client)
    game = app.config['WEB_GAMES'][data['code']].engine
    game.turn = game.config.turns + 1
    origins = list(game.planets)
    game.fleets.append(Fleet(0, origins[0], origins[1], 1, 55, 3))
    public = {'X-Game-Code':data['code']}
    assert client.post('/api/game/end-turn', headers=public).status_code == 409
    assert game.fleets[0].turns_left == 3
    assert client.post('/api/game/end-turn', headers=host).status_code == 200
    assert game.fleets[0].turns_left == 2


@pytest.mark.parametrize('header,value', [
    ('X-Player-ID','1'*5000), ('X-Player-ID','99'), ('X-Player-ID','x'),
    ('X-Player-ID','١'), ('X-Seat-Token','ÿ'), ('X-Host-Token','ÿ'),
    ('X-Access-Code','ÿ'), ('X-Admin-Code','ÿ'), ('X-Seat-Token','x'*33),
    ('X-Host-Token','x'*33), ('X-Access-Code','x'*257),
])
def test_malformed_authentication_headers_return_400_not_500(header,value):
    app = create_app(access_code='')
    app.testing = True
    client = app.test_client()
    _, host = create(client)
    response = client.get('/api/game', headers={**host, header:value})
    assert response.status_code == 400
    assert response.is_json


def test_room_creation_rate_limit_and_window_reset(monkeypatch):
    import galactic_conquest.web as web
    now = [1000.0]
    monkeypatch.setattr(web.time, 'monotonic', lambda: now[0])
    client = create_app(access_code='').test_client()
    for _ in range(5): create(client)
    blocked = client.post('/api/games', json={})
    assert blocked.status_code == 429
    assert blocked.headers['Retry-After'] == '60'
    now[0] += 61
    create(client)


def test_persistent_quota_cannot_be_bypassed_by_headers_or_restart(tmp_path):
    path = tmp_path / 'security.sqlite3'
    app = create_app(access_code='', storage_path=path)
    app.config.update(CREATION_RATE_LIMIT=100, MAX_ROOMS_PER_CLIENT=2)
    client = app.test_client()
    data, host = create(client)
    create(client)
    assert client.post('/api/games', json={}, headers={'X-Forwarded-For':'1.2.3.4'}).status_code == 429
    restored = create_app(access_code='', storage_path=path)
    restored.config.update(CREATION_RATE_LIMIT=100, MAX_ROOMS_PER_CLIENT=2)
    fresh = restored.test_client()
    assert fresh.post('/api/games', json={}).status_code == 429
    assert fresh.delete('/api/game', headers={'X-Game-Code':data['code']}).status_code == 403
    assert fresh.delete('/api/game', headers=host).status_code == 204
    create(fresh)
    assert data['code'] not in create_app(access_code='', storage_path=path).config['WEB_GAMES']


def test_admin_cleanup_requires_separate_credential():
    app = create_app(access_code='', admin_code='administrative-secret')
    client = app.test_client()
    data, host = create(client)
    endpoint = '/api/admin/games/' + data['code']
    assert client.delete(endpoint).status_code == 403
    assert client.delete(endpoint, headers=host).status_code == 403
    assert client.delete(endpoint, headers={'X-Admin-Code':'administrative-secret'}).status_code == 204
    assert client.get('/api/game', headers=host).status_code == 404
    disabled = create_app(access_code='', admin_code='').test_client()
    assert disabled.delete(endpoint, headers={'X-Admin-Code':''}).status_code == 403


def test_rematches_cannot_bypass_room_quota():
    app = create_app(access_code='')
    app.config['MAX_ROOMS_PER_CLIENT'] = 1
    client = app.test_client()
    data, host = create(client)
    game = app.config['WEB_GAMES'][data['code']].engine
    game.turn = game.config.turns + 1
    assert client.post('/api/game/rematch', headers={**host, 'X-Player-ID':'0'}).status_code == 429
    assert len(app.config['WEB_GAMES']) == 1


def test_zero_damage_save_is_rejected_and_round_guards_do_not_mutate_state():
    # A regression must fail under a deadline instead of hanging the test runner.
    code = '''
from galactic_conquest.engine import GalacticConquest, GameConfig, Fleet, GameError
x = GalacticConquest.new(GameConfig(players=2, planets=2, events=False), starting_planets=('A','B'))
for planet in x.planets.values(): planet.kill_pct, planet.home = 0, False
x.fleets.append(Fleet(0,'A','B',1,0,1))
try: GalacticConquest.from_dict(x.to_dict())
except GameError: pass
else: raise AssertionError('unsafe save accepted')
for transit in (False, True):
    x.turn = x.config.turns + 1 if transit else 1
    before = x.to_dict()
    try:
        (x.resolve_transit_round if transit else x.resolve_round)(record_battles=True)
    except GameError: pass
    else: raise AssertionError('zero-damage battle was not rejected')
    assert x.to_dict() == before
try: x._resolve_arrival(x.fleets[0])
except GameError: pass
else: raise AssertionError('direct arrival guard missing')
'''
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr


def test_zero_attack_is_valid_when_defender_can_deal_damage():
    game = GalacticConquest.new(GameConfig(players=2, planets=2, events=False), starting_planets=('A','B'))
    game.planets['B'].kill_pct, game.planets['B'].home = 100, False
    game.fleets.append(Fleet(0,'A','B',1,0,1))
    loaded = GalacticConquest.from_dict(game.to_dict())
    loaded.resolve_round()
    assert loaded.planets['B'].owner == 1
    assert not loaded.fleets


def test_unarmed_fleet_can_still_capture_an_empty_neutral_planet():
    game = GalacticConquest.new(GameConfig(players=2, planets=3, events=False), starting_planets=('A','B'))
    game.planets['C'].ships, game.planets['C'].kill_pct = 0, 0
    game.fleets.append(Fleet(0,'A','C',1,0,1))
    loaded = GalacticConquest.from_dict(game.to_dict())
    loaded.resolve_round()
    assert loaded.planets['C'].owner == 0


@pytest.mark.parametrize('kwargs', [{'access_code':'ÿ'}, {'admin_code':'short'}, {'admin_code':'ÿ'*16}])
def test_invalid_authentication_configuration_fails_at_startup(kwargs):
    with pytest.raises(ValueError): create_app(**kwargs)


def test_admin_cleanup_also_requires_normal_server_access_code():
    app = create_app(access_code='server-access-secret', admin_code='administrative-secret')
    client = app.test_client()
    created = client.post('/api/games', json={}, headers={'X-Access-Code':'server-access-secret'}).get_json()
    endpoint = '/api/admin/games/' + created['code']
    assert client.delete(endpoint, headers={'X-Admin-Code':'administrative-secret'}).status_code == 401
    assert client.delete(endpoint, headers={'X-Admin-Code':'administrative-secret',
                         'X-Access-Code':'server-access-secret'}).status_code == 204


def test_simple_form_posts_do_not_consume_json_creation_rate_limit():
    client = create_app(access_code='').test_client()
    for _ in range(6):
        assert client.post('/api/games', data={'name':'Rejected form'}).status_code == 400
    create(client)
