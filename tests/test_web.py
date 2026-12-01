import re

import pytest

flask = pytest.importorskip("flask")

from galactic_conquest.web import PlanetEvent, create_app


def _host_headers(client, code):
    """Explicit creator credentials for existing pass-and-play scenarios."""
    session = client.application.config['WEB_GAMES'].get(code)
    return {'X-Host-Token': session.host_token} if session and session.play_mode == 'shared_screen' else {}


@pytest.fixture
def client(monkeypatch):
    # These API scenarios use fixed homes so orders can name A and B explicitly.
    from galactic_conquest.engine import GalacticConquest, LABELS
    new_game = GalacticConquest.new
    def fixed_game(config, names=None):
        return new_game(config, names, starting_planets=LABELS[:config.players])
    monkeypatch.setattr(GalacticConquest, "new", fixed_game)
    app = create_app(access_code=None)
    app.testing = True
    return app.test_client()


def test_web_home_and_security_headers(client):
    response = client.get("/")

    assert response.status_code == 200
    assert b"Start a new game" in response.data
    assert b"Recent events" not in response.data
    assert b'id="message-ticker"' in response.data
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] != "no-store"


def test_create_and_join_a_room_from_another_client(client):
    created = client.post(
        "/api/games",
        json={
            "players": 2,
            "planets": 6,
            "turns": 2,
            "events": False,
            "eventLevel": "medium",
        },
    )

    assert created.status_code == 201
    payload = created.get_json()
    code = payload["code"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{32}", code)
    assert payload["state"]["status"] == "playing"
    assert payload["state"]["activePlayerId"] == 0
    assert payload["state"]["empire"]["name"] == payload["state"]["players"][0]["name"]

    second_device = client.application.test_client()
    joined = second_device.get("/api/game", headers={"X-Game-Code": code, **_host_headers(client, code)})

    assert joined.status_code == 200
    assert joined.get_json()["players"] == payload["state"]["players"]


def test_computer_players_take_turns_between_human_players(client):
    created = client.post(
        "/api/games",
        json={
            "players": 4,
            "planets": 8,
            "turns": 2,
            "events": False,
            "computerPlayers": [None, "low", "medium", None],
        },
    )

    assert created.status_code == 201
    payload = created.get_json()
    code = payload["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    assert payload["state"]["activePlayerId"] == 0
    assert [
        player["computerSkill"] for player in payload["state"]["players"]
    ] == [None, "low", "medium", None]

    next_human = client.post(
        "/api/game/end-turn", headers=headers, json={}
    ).get_json()

    engine = client.application.config["WEB_GAMES"][code].engine
    assert next_human["activePlayerId"] == 3
    assert {fleet.owner for fleet in engine.fleets} == {1, 2}


def test_game_starts_after_automatic_first_player_computer_turn(client):
    created = client.post(
        "/api/games",
        json={
            "players": 2,
            "planets": 4,
            "turns": 2,
            "events": False,
            "computerPlayers": ["high", None],
        },
    )

    assert created.status_code == 201
    payload = created.get_json()
    assert payload["state"]["activePlayerId"] == 1
    assert payload["state"]["players"][0]["name"] == "Computer (High)"
    engine = client.application.config["WEB_GAMES"][payload["code"]].engine
    assert [fleet.owner for fleet in engine.fleets] == [0]


def test_planet_intel_includes_current_and_initial_production(client):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 2, "events": False},
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    engine = client.application.config["WEB_GAMES"][code].engine
    initial_production = engine.planets["C"].production
    engine.discovered_planets[0].add("C")
    engine.planets["C"].production = initial_production + 1
    discovered_production = engine.planets["C"].production

    state = client.get("/api/game", headers=headers).get_json()
    planets = {planet["label"]: planet for planet in state["planets"]}

    assert planets["C"]["production"] == discovered_production
    assert planets["C"]["initialProduction"] == discovered_production
    assert planets["B"]["known"] is False
    assert "initialProduction" not in planets["B"]

    engine.planets["C"].production += 1
    updated = client.get("/api/game", headers=headers).get_json()
    planets = {planet["label"]: planet for planet in updated["planets"]}
    assert planets["C"]["production"] == discovered_production + 1
    assert planets["C"]["initialProduction"] == discovered_production


def test_turns_advance_then_transit_rounds_complete(client):
    created = client.post(
        "/api/games",
        json={
            "players": 2,
            "planets": 4,
            "turns": 1,
            "events": False,
            "eventLevel": "low",
        },
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    session = client.application.config["WEB_GAMES"][code]
    session.engine.issue_order(0, "A", "B", 1)
    session.engine.fleets[0].turns_left = 3

    player_two = client.post("/api/game/end-turn", headers=headers, json={}).get_json()
    assert player_two["activePlayerId"] == 1

    transit = client.post("/api/game/end-turn", headers=headers, json={}).get_json()
    assert transit["status"] == "transit"
    assert transit["activePlayerId"] is None
    while transit["status"] == "transit":
        transit = client.post(
            "/api/game/end-turn", headers=headers, json={}
        ).get_json()
    assert transit["status"] == "finished"


@pytest.mark.parametrize(
    "payload",
    (
        {"players": True, "planets": 4, "turns": 1},
        {"players": 2, "planets": 1, "turns": 1},
        {"players": 2, "planets": 4, "turns": 1001},
        {"players": 2, "planets": 4, "turns": 1, "eventLevel": "wild"},
        {"players": 2, "planets": 4, "turns": 1, "unexpected": True},
        {"players": 2, "planets": 4, "turns": 1, "computerPlayers": ["low"]},
        {"players": 2, "planets": 4, "turns": 1, "computerPlayers": ["wild", None]},
        {"players": 2, "planets": 4, "turns": 1, "computerPlayers": ["low", "high"]},
    ),
)
def test_create_game_rejects_invalid_settings(client, payload):
    response = client.post("/api/games", json=payload)

    assert response.status_code == 400
    assert "error" in response.get_json()


def test_game_code_is_required_and_unknown_codes_are_not_found(client):
    missing = client.get("/api/game")
    unknown = client.get(
        "/api/game", headers={"X-Game-Code": "a" * 32, **_host_headers(client, "a" * 32)}
    )

    assert missing.status_code == 404
    assert unknown.status_code == 404


def test_remote_access_code_is_required_for_api_calls():
    app = create_app(access_code="0123456789abcdef")
    client = app.test_client()

    denied = client.post("/api/games", json={})
    allowed = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 1},
        headers={"X-Access-Code": "0123456789abcdef"},
    )

    assert denied.status_code == 401
    assert allowed.status_code == 201


def test_order_requires_current_player_owned_origin(client):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 1, "events": False},
    )
    code = created.get_json()["code"]
    response = client.post(
        "/api/game/orders",
        headers={"X-Game-Code": code, **_host_headers(client, code)},
        json={"origin": "B", "destination": "A", "ships": 1},
    )

    assert response.status_code == 400
    assert "not controlled" in response.get_json()["error"]


def test_fleet_order_is_shared_with_another_device(client):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 2, "events": False},
    )
    code = created.get_json()["code"]
    before_ships = created.get_json()["state"]["empire"]["ships"]
    order = client.post(
        "/api/game/orders",
        headers={"X-Game-Code": code, **_host_headers(client, code)},
        json={"origin": "A", "destination": "B", "ships": 3},
    )

    assert order.status_code == 200
    assert len(order.get_json()["fleets"]) == 1
    assert order.get_json()["empire"]["ships"] == before_ships - 3

    joined_state = client.application.test_client().get(
        "/api/game", headers={"X-Game-Code": code, **_host_headers(client, code)}
    )
    assert len(joined_state.get_json()["fleets"]) == 1


def test_fleets_are_private_until_post_turn_transit_phase(client):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 1, "events": False},
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    engine = client.application.config["WEB_GAMES"][code].engine
    engine.issue_order(0, "A", "B", 1)
    engine.issue_order(1, "B", "A", 1)
    for fleet in engine.fleets:
        fleet.turns_left = engine.travel_time(fleet.origin, fleet.destination) + 2

    player_one = client.get("/api/game", headers=headers).get_json()
    assert [fleet["ownerId"] for fleet in player_one["fleets"]] == [0]
    assert player_one["fleets"][0]["showShip"] is True
    assert player_one["fleets"][0]["progress"] == 0

    client.post("/api/game/end-turn", headers=headers, json={})
    player_two = client.get("/api/game", headers=headers).get_json()
    assert [fleet["ownerId"] for fleet in player_two["fleets"]] == [1]
    assert player_two["fleets"][0]["showShip"] is True

    transit = client.post("/api/game/end-turn", headers=headers, json={}).get_json()
    assert transit["status"] == "transit"
    assert {fleet["ownerId"] for fleet in transit["fleets"]} == {0, 1}
    assert all(fleet["showShip"] is False for fleet in transit["fleets"])


def test_active_players_ship_progresses_along_its_route(client):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 2, "events": False},
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    engine = client.application.config["WEB_GAMES"][code].engine
    engine.planets["A"].x, engine.planets["A"].y = 0, 0
    engine.planets["B"].x, engine.planets["B"].y = 10, 0

    order = client.post(
        "/api/game/orders",
        headers=headers,
        json={"origin": "A", "destination": "B", "ships": 1},
    ).get_json()
    assert order["fleets"][0]["progress"] == 0

    client.post("/api/game/end-turn", headers=headers, json={})
    next_round = client.post("/api/game/end-turn", headers=headers, json={}).get_json()

    assert next_round["activePlayerId"] == 0
    assert len(next_round["fleets"]) == 1
    assert next_round["fleets"][0]["progress"] == 0.2
    assert next_round["fleets"][0]["showShip"] is True


def test_planet_event_persists_until_acknowledged_and_is_player_private(client):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 3, "events": True},
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    engine = client.application.config["WEB_GAMES"][code].engine
    planet = engine.planets["A"]
    event_pending = True

    def production_disaster():
        nonlocal event_pending
        if not event_pending:
            return None
        event_pending = False
        planet.production -= 1
        return f"Morale falls on A: production is now {planet.production}."

    engine._random_event = production_disaster

    client.post("/api/game/end-turn", headers=headers, json={})
    player_one = client.post(
        "/api/game/end-turn", headers=headers, json={}
    ).get_json()
    planets = {planet["label"]: planet for planet in player_one["planets"]}
    assert planets["A"]["events"] == [
        {
            "id": 1,
            "message": "Morale falls on A: production is now 4.",
            "type": "production_decreased",
        }
    ]
    assert planets["B"]["known"] is False
    assert "events" not in planets["B"]

    player_two = client.post(
        "/api/game/end-turn", headers=headers, json={}
    ).get_json()
    planets = {planet["label"]: planet for planet in player_two["planets"]}
    assert planets["A"]["known"] is False
    assert "events" not in planets["A"]

    next_round = client.post(
        "/api/game/end-turn", headers=headers, json={}
    ).get_json()
    planets = {planet["label"]: planet for planet in next_round["planets"]}
    assert planets["A"]["events"] == [
        {
            "id": 1,
            "message": "Morale falls on A: production is now 4.",
            "type": "production_decreased",
        }
    ]

    acknowledgement_attempt = client.post(
        "/api/game/events/acknowledge",
        headers=headers,
        json={"eventId": 1, "playerId": 0},
    )
    assert acknowledgement_attempt.status_code == 409
    assert "remain highlighted" in acknowledgement_attempt.get_json()["error"]

    still_highlighted = client.get("/api/game", headers=headers).get_json()
    planets = {planet["label"]: planet for planet in still_highlighted["planets"]}
    assert planets["A"]["events"] == [
        {
            "id": 1,
            "message": "Morale falls on A: production is now 4.",
            "type": "production_decreased",
        }
    ]


@pytest.mark.parametrize(
    ("change", "expected_category"),
    (
        ("increase", "production_increased"),
        ("ownership", "ownership_changed"),
        ("no_change", "other"),
    ),
)
def test_planet_event_category_reflects_actual_planet_change(
    client, change, expected_category
):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 3, "events": True},
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    engine = client.application.config["WEB_GAMES"][code].engine
    planet = engine.planets["A"]
    if change == "ownership":
        engine.planets["C"].owner = 0
    if change == "no_change":
        planet.production = 12

    def apply_planet_change():
        if change == "increase":
            planet.production += 1
            return f"Strong economy on A: production is now {planet.production}."
        if change == "ownership":
            new_owner = next(
                player for player in engine.players if player.id != planet.owner
            )
            planet.owner = new_owner.id
            engine.discovered_planets.setdefault(new_owner.id, set()).add("A")
            return (
                f"Residents of A transfer their allegiance to {new_owner.name}; "
                f"{planet.ships} ships remain."
            )
        return "Strong economy on A: production is now 12."

    engine._random_event = apply_planet_change

    client.post("/api/game/end-turn", headers=headers, json={})
    result = client.post("/api/game/end-turn", headers=headers, json={}).get_json()

    planets = {planet["label"]: planet for planet in result["planets"]}
    assert planets["A"]["events"][0]["type"] == expected_category
    if expected_category == "production_increased":
        acknowledgement_attempt = client.post(
            "/api/game/events/acknowledge",
            headers=headers,
            json={"eventId": 1, "playerId": result["activePlayerId"]},
        )
        assert acknowledgement_attempt.status_code == 409
        still_highlighted = client.get("/api/game", headers=headers).get_json()
        planets = {planet["label"]: planet for planet in still_highlighted["planets"]}
        assert planets["A"]["events"][0]["type"] == "production_increased"


def test_event_acknowledgement_rejects_another_players_turn(client):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 2, "events": True},
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    session = client.application.config["WEB_GAMES"][code]
    session.planet_events.append(PlanetEvent(1, "A", "A test event."))

    response = client.post(
        "/api/game/events/acknowledge",
        headers=headers,
        json={"eventId": 1, "playerId": 1},
    )
    assert response.status_code == 409
    assert session.planet_events[0].acknowledged_by == set()


@pytest.mark.parametrize(
    ("commentary", "expected_ticker"),
    (
        (
            "Cartographers are requesting fresh route data from passing captains.",
            ["Cartographers are requesting fresh route data from passing captains."],
        ),
        ("Territory report: Player 1 currently controls 1 planets.", []),
    ),
)
def test_ticker_only_shows_public_commentary_not_game_changes(
    client, commentary, expected_ticker
):
    created = client.post(
        "/api/games",
        json={"players": 2, "planets": 4, "turns": 3, "events": True},
    )
    code = created.get_json()["code"]
    headers = {"X-Game-Code": code, **_host_headers(client, code)}
    engine = client.application.config["WEB_GAMES"][code].engine
    planet = engine.planets["A"]
    default_message = "Galactic command channels are standing by."
    event_message = "Morale falls on A: production is now 4."

    def production_disaster():
        planet.production = 4
        return event_message

    engine._random_event = production_disaster
    engine._turn_commentary = lambda: commentary

    order = client.post(
        "/api/game/orders",
        headers=headers,
        json={"origin": "A", "destination": "B", "ships": 1},
    ).get_json()
    assert order["tickerMessages"] == [default_message]
    assert "messages" not in order

    client.post("/api/game/end-turn", headers=headers, json={})
    resolved_round = client.post(
        "/api/game/end-turn", headers=headers, json={}
    ).get_json()
    planets = {planet["label"]: planet for planet in resolved_round["planets"]}
    assert planets["A"]["events"][0]["message"] == event_message
    assert resolved_round["tickerMessages"] == [default_message, *expected_ticker]
    assert event_message not in resolved_round["tickerMessages"]


def test_reject_player_count_before_building_default_seats(client):
    # This value overflows a Python list allocation if used before validation.
    response = client.post('/api/games', json={'players': 10**30})
    assert response.status_code == 400
    assert 'between 2 and 7' in response.get_json()['error']


def test_shared_screen_handoff_returns_next_players_intel(client):
    created = client.post('/api/games', json={'events': False}).get_json()
    headers = {'X-Game-Code': created['code'], **_host_headers(client, created['code'])}
    state = client.post('/api/game/end-turn', headers=headers).get_json()
    assert state['viewerPlayerId'] == state['activePlayerId'] == 1
    assert {p['label'] for p in state['planets'] if p['known']} == {'B'}
    assert state == client.get('/api/game', headers=headers).get_json()


def test_multiple_device_seats_keep_their_intel_across_turns(client):
    created = client.post('/api/games', json={
        'playMode': 'multiple_devices', 'events': False,
    }).get_json()
    room = {'X-Game-Code': created['code'], **_host_headers(client, created['code'])}
    tokens = {}
    for player_id in (0, 1):
        response = client.post('/api/game/player', headers=room,
                               json={'playerId': player_id, 'name': f'Captain {player_id}'})
        assert response.status_code == 200
        tokens[player_id] = response.get_json()['seatToken']
    first = dict(room, **{'X-Player-ID': '0', 'X-Seat-Token': tokens[0]})
    second = dict(room, **{'X-Player-ID': '1', 'X-Seat-Token': tokens[1]})
    assert client.post('/api/game/end-turn', headers=room).status_code == 409
    assert client.post('/api/game/end-turn', headers=second).status_code == 409
    state = client.post('/api/game/end-turn', headers=first).get_json()
    assert state['activePlayerId'] == 1
    assert state['viewerPlayerId'] == 0
    assert {p['label'] for p in state['planets'] if p['known']} == {'A'}
    joined = client.get('/api/game', headers=second).get_json()
    assert {p['label'] for p in joined['planets'] if p['known']} == {'B'}
    assert client.post('/api/game/end-turn', headers=second).status_code == 200


def test_map_ownership_updates_without_revealing_planet_stats(client):
    from galactic_conquest.engine import Fleet
    created = client.post('/api/games', json={'events': False}).get_json()
    headers = {'X-Game-Code': created['code'], **_host_headers(client, created['code'])}
    engine = client.application.config['WEB_GAMES'][created['code']].engine
    target = engine.planets['C']
    before = client.get('/api/game', headers=headers).get_json()
    neutral = next(p for p in before['planets'] if p['label'] == 'C')
    assert neutral['ownerId'] is None
    engine._resolve_arrival(Fleet(1, 'B', 'C', 1000, 100, 1))
    state = client.get('/api/game', headers=headers).get_json()
    captured = next(p for p in state['planets'] if p['label'] == 'C')
    assert captured['known'] is False
    assert captured['ownerId'] == 1
    assert captured['ownerColor'] == engine.player(1).color
    assert not {'ships', 'production', 'killPercent'} & captured.keys()


@pytest.mark.parametrize(('name', 'expected'), [
    ('  Sunday night conquest  ', 'Sunday night conquest'),
    ('', 'Galactic Conquest'),
    ('   ', 'Galactic Conquest'),
    ('星の戦い 🚀', '星の戦い 🚀'),
    ('x' * 60, 'x' * 60),
])
def test_custom_game_name_is_shared_with_joining_players(client, name, expected):
    created = client.post('/api/games', json={'name': name, 'events': False})
    assert created.status_code == 201
    payload = created.get_json()
    assert payload['state']['name'] == expected
    headers = {'X-Game-Code': payload['code'], **_host_headers(client, payload['code'])}
    joined = client.application.test_client().get('/api/game', headers=headers)
    assert joined.get_json()['name'] == expected
    advanced = client.post('/api/game/end-turn', headers=headers)
    assert advanced.get_json()['name'] == expected


@pytest.mark.parametrize('name', [None, 42, [], {}, 'x' * 61, 'bad\nname', 'bad\x00name'])
def test_invalid_game_names_are_rejected(client, name):
    response = client.post('/api/games', json={'name': name})
    assert response.status_code == 400
    assert not client.application.config['WEB_GAMES']


@pytest.mark.parametrize('duplicate_name', ['Friday', 'FRIDAY', '  Friday  ', '  FRIDAY  '])
def test_custom_names_are_unique_ignoring_case_and_whitespace(client, duplicate_name):
    first = client.post('/api/games', json={'name': 'Friday'})
    assert first.status_code == 201
    duplicate = client.post('/api/games', json={'name': duplicate_name})
    assert duplicate.status_code == 409
    assert duplicate.get_json()['error'] == 'That game name is already in use. Choose another name.'
    assert len(client.application.config['WEB_GAMES']) == 1



@pytest.mark.parametrize('identifier', ['Friday campaign', ' FRIDAY CAMPAIGN '])
def test_join_by_name_resolves_code_for_normal_game_requests(client, identifier):
    created = client.post('/api/games', json={'name': 'Friday campaign'}).get_json()
    joined = client.post('/api/games/join', json={'identifier': identifier})
    assert joined.status_code == 200
    assert joined.get_json()['code'] == created['code']
    state = client.get('/api/game', headers={'X-Game-Code': joined.get_json()['code'], **_host_headers(client, joined.get_json()['code'])})
    assert state.get_json()['name'] == 'Friday campaign'


def test_unnamed_games_still_join_by_code(client):
    for _ in range(2):
        created = client.post('/api/games', json={}).get_json()
        response = client.post('/api/games/join', json={'identifier': created['code']})
        assert response.get_json()['code'] == created['code']
    assert client.post('/api/games/join', json={'identifier': 'Galactic Conquest'}).status_code == 404


@pytest.mark.parametrize('identifier', ['', ' ', None, 42, [], 'x'*61, 'bad\nname'])
def test_join_rejects_invalid_identifiers(client, identifier):
    assert client.post('/api/games/join', json={'identifier': identifier}).status_code == 400


def test_expired_game_name_can_be_reused(client):
    from galactic_conquest.web import GAME_TTL_SECONDS
    created = client.post('/api/games', json={'name': 'Friday'}).get_json()
    client.application.config['WEB_GAMES'][created['code']].last_access -= GAME_TTL_SECONDS + 1
    assert client.post('/api/games/join', json={'identifier': 'Friday'}).status_code == 404
    assert client.post('/api/games', json={'name': 'Friday'}).status_code == 201


def test_name_join_requires_server_access_code():
    app = create_app(access_code='private-server-access')
    client = app.test_client()
    headers = {'X-Access-Code': 'private-server-access'}
    client.post('/api/games', headers=headers, json={'name': 'Friday'})
    assert client.post('/api/games/join', json={'identifier': 'Friday'}).status_code == 401
    assert client.post('/api/games/join', headers=headers, json={'identifier': 'Friday'}).status_code == 200


def test_multidevice_lobby_starts_when_last_human_saves_name(client):
    created = client.post('/api/games', json={
        'playMode': 'multiple_devices', 'computerPlayers': ['low', None, None],
        'players': 3, 'events': False,
    }).get_json()
    room = {'X-Game-Code': created['code'], **_host_headers(client, created['code'])}
    host = dict(room, **{'X-Host-Token': created['hostToken'], 'X-Player-ID': '1'})
    engine = client.application.config['WEB_GAMES'][created['code']].engine
    assert created['state']['status'] == 'lobby'
    assert created['state']['activePlayerId'] is None
    assert not engine.fleets  # Computers wait for the humans.
    assert created['state']['players'][0]['ready'] is True
    assert client.post('/api/game/start', headers=host).status_code == 409
    assert client.post('/api/game/end-turn', headers=host).status_code == 409
    assert client.post('/api/game/orders', headers=host, json={
        'origin': 'B', 'destination': 'A', 'ships': 1}).status_code == 409
    first = client.post('/api/game/player', headers=room,
                        json={'playerId': 1, 'name': '  Alice  '}).get_json()
    assert 'seatToken' in first
    assert client.get('/api/game', headers=room).get_json()['status'] == 'lobby'
    assert not engine.fleets
    second_device = client.application.test_client()
    second = second_device.post('/api/game/player', headers=room,
                                json={'playerId': 2, 'name': 'Bob'})
    assert second.status_code == 200
    lobby = second_device.get('/api/game', headers=room).get_json()
    assert [p['name'] for p in lobby['players']][1:] == ['Alice', 'Bob']
    assert lobby['canStart'] is True
    assert lobby['isHost'] is False
    assert 'hostToken' not in lobby and 'seatToken' not in lobby
    assert second_device.post('/api/game/start', headers=room).status_code == 403
    started = lobby
    assert started['status'] == 'playing'
    assert started['activePlayerId'] == 1
    assert engine.fleets  # First computer takes its turn on start.
    assert client.post('/api/game/start', headers=host).status_code == 409
    assert client.post('/api/game/player', headers=host,
                       json={'playerId': 1, 'name': 'New Alice'}).status_code == 409


def test_lobby_reserved_seat_cannot_be_overwritten_and_owner_can_rename(client):
    created = client.post('/api/games', json={'playMode': 'multiple_devices'}).get_json()
    room = {'X-Game-Code': created['code'], **_host_headers(client, created['code'])}
    first = client.post('/api/game/player', headers=room,
                        json={'playerId': 0, 'name': 'Alice'}).get_json()
    assert client.post('/api/game/player', headers=room,
                       json={'playerId': 0, 'name': 'Impostor'}).status_code == 409
    owner = dict(room, **{'X-Seat-Token': first['seatToken']})
    assert client.post('/api/game/player', headers=owner,
                       json={'playerId': 0, 'name': 'Captain Alice'}).status_code == 200
    assert client.post('/api/game/player', headers=room,
                       json={'playerId': 1, 'name': 'captain alice'}).status_code == 409
    # Moving a reservation makes the previous seat available again.
    assert client.post('/api/game/player', headers=owner,
                       json={'playerId': 1, 'name': 'Alice'}).status_code == 200
    state = client.get('/api/game', headers=room).get_json()
    assert [p['ready'] for p in state['players']] == [False, True]


@pytest.mark.parametrize('player_id,name', [
    (0, ''), (0, '   '), (0, 'x'*21), (0, 'bad\nname'), (0, None),
    (-1, 'Alice'), (2, 'Alice'), (True, 'Alice'),
])
def test_lobby_rejects_invalid_player_names_or_seats(client, player_id, name):
    created = client.post('/api/games', json={'playMode': 'multiple_devices'}).get_json()
    response = client.post('/api/game/player', headers={'X-Game-Code': created['code'], **_host_headers(client, created['code'])},
                           json={'playerId': player_id, 'name': name})
    assert response.status_code == 400
    assert not any(p['ready'] for p in client.get('/api/game', headers={
        'X-Game-Code': created['code'], **_host_headers(client, created['code'])}).get_json()['players'])


def test_fresh_join_has_no_player_until_seat_is_reserved(client):
    created = client.post('/api/games', json={
        'name': 'Open lobby', 'playMode': 'multiple_devices',
    }).get_json()
    assert created['state']['viewerPlayerId'] is None
    assert created['state']['empire'] is None
    other = client.application.test_client()
    joined = other.post('/api/games/join', json={'identifier': created['code']}).get_json()
    room = {'X-Game-Code': joined['code'], **_host_headers(client, joined['code'])}
    for headers in (room, dict(room, **{'X-Player-ID': '0'})):
        state = other.get('/api/game', headers=headers).get_json()
        assert state['status'] == 'lobby'
        assert state['viewerPlayerId'] is None
        assert state['empire'] is None
    claim = other.post('/api/game/player', headers=room,
                       json={'playerId': 1, 'name': 'Bob'}).get_json()
    reserved = dict(room, **{'X-Player-ID': '1', 'X-Seat-Token': claim['seatToken']})
    assert other.get('/api/game', headers=reserved).get_json()['viewerPlayerId'] == 1
    # An ID alone, or another player's token, cannot select a reserved seat.
    stale = dict(room, **{'X-Player-ID': '0', 'X-Seat-Token': claim['seatToken']})
    assert other.get('/api/game', headers=stale).get_json()['viewerPlayerId'] is None


def test_one_human_and_computers_start_on_human_reservation(client):
    created = client.post('/api/games', json={
        'playMode': 'multiple_devices', 'players': 3,
        'computerPlayers': ['low', None, 'high'], 'events': False,
    }).get_json()
    room = {'X-Game-Code': created['code'], **_host_headers(client, created['code'])}
    assert [p['ready'] for p in created['state']['players']] == [True, False, True]
    assert created['state']['status'] == 'lobby'
    saved = client.post('/api/game/player', headers=room,
                        json={'playerId': 1, 'name': 'Alice'})
    assert saved.status_code == 200
    state = client.get('/api/game', headers=room).get_json()
    assert state['status'] == 'playing'
    assert state['activePlayerId'] == 1
    assert all(p['ready'] for p in state['players'])


def test_simultaneous_final_reservations_start_only_once(client, monkeypatch):
    import threading
    import galactic_conquest.web as web
    calls = []
    original = web.computer_turn

    def track_computer(game, player_id, skill):
        calls.append(player_id)
        return original(game, player_id, skill)

    monkeypatch.setattr(web, 'computer_turn', track_computer)
    created = client.post('/api/games', json={
        'playMode': 'multiple_devices', 'players': 3,
        'computerPlayers': ['low', None, None], 'events': False,
    }).get_json()
    room = {'X-Game-Code': created['code'], **_host_headers(client, created['code'])}

    def reserve(player_id):
        with client.application.test_client() as device:
            return device.post('/api/game/player', headers=room,
                               json={'playerId': player_id, 'name': f'Captain {player_id}'}).status_code

    results = []
    barrier = threading.Barrier(2)

    def join_together(player_id):
        barrier.wait(timeout=5)
        results.append(reserve(player_id))

    threads = [threading.Thread(target=join_together, args=(player_id,)) for player_id in (1, 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()
    assert results == [200, 200]
    assert calls == [0]
    assert client.get('/api/game', headers=room).get_json()['status'] == 'playing'
    assert reserve(2) == 409
    assert calls == [0]
