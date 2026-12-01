"""Small web server for the mobile-friendly Galactic Conquest interface."""

from __future__ import annotations

import argparse
import hmac
import ipaddress
import copy
import hashlib
from collections import OrderedDict, deque
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_from_directory

from .engagement import GameStore, record_round, record_snapshot, touch_turn, achievements, week_key
from .ai import computer_turn
from .engine import (
    COMPUTER_SKILLS,
    MAX_EVENT_CHANCE,
    MIN_EVENT_CHANCE,
    NORMAL_EVENT_CHANCE,
    GameConfig,
    GameError,
    GalacticConquest,
)

WEB_ROOT = Path(__file__).with_name("web_static")
GAME_CODE_PATTERN = re.compile(r"[A-Za-z0-9_-]{32}\Z")
GAME_TTL_SECONDS = 30 * 24 * 60 * 60
MAX_ACTIVE_GAMES = 100
EVENT_LEVELS = {
    "low": max(MIN_EVENT_CHANCE, NORMAL_EVENT_CHANCE - 3),
    "medium": NORMAL_EVENT_CHANCE,
    "high": min(MAX_EVENT_CHANCE, NORMAL_EVENT_CHANCE + 3),
}
DEFAULT_TICKER_MESSAGE = "Galactic command channels are standing by."
PUBLIC_TICKER_MESSAGES = frozenset(
    {
        "Sector weather stations report a vivid meteor shower beyond the outer routes.",
        "The Galactic Beacon is relaying civilian traffic across the inhabited systems.",
        "A trade bulletin lists a refurbished survey craft; delivery is negotiable.",
        "Cartographers are requesting fresh route data from passing captains.",
        "Command analysts recommend checking fleet destinations before issuing new orders.",
        "Long-range diplomacy is quiet; several systems are waiting for the next move.",
    }
)


@dataclass
class PlanetEvent:
    id: int
    planet: str
    message: str
    acknowledged_by: set[int] = field(default_factory=set)
    category: str = "other"


@dataclass
class WebGame:
    engine: GalacticConquest
    turn_order: list[int]
    turn_order_index: int = 0
    ticker_messages: list[str] = field(
        default_factory=lambda: [DEFAULT_TICKER_MESSAGE]
    )
    planet_events: list[PlanetEvent] = field(default_factory=list)
    next_planet_event_id: int = 1
    last_access: float = field(default_factory=time.time)
    initial_production_by_player: dict[int, dict[str, int]] = field(
        default_factory=dict
    )
    play_mode: str = "shared_screen"
    name: str = "Galactic Conquest"
    join_name: str | None = None
    started: bool = True
    host_token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    seat_tokens: dict[int, str] = field(default_factory=dict)
    settings: dict = field(default_factory=dict)
    reports: dict = field(default_factory=dict)
    replay: list = field(default_factory=list)
    chat: list = field(default_factory=list)
    alliance_offers: list = field(default_factory=list)
    rematch_code: str | None = None
    turn_started_at: float = field(default_factory=time.time)
    turn_durations: list = field(default_factory=list)
    timed_out: list = field(default_factory=list)
    creator_key: str = ""


def _planet_event_label(message: str, planet_labels: set[str]) -> str | None:
    event_prefixes = (
        "New ships reach ",
        "Strong economy on ",
        "Morale falls on ",
        "Ammunition improves on ",
        "Bad ammunition reaches ",
    )
    if message.startswith("Residents of "):
        label = message[len("Residents of "):].partition(
            " transfer their allegiance to "
        )[0]
    else:
        prefix = next(
            (prefix for prefix in event_prefixes if message.startswith(prefix)),
            None,
        )
        if prefix is None:
            return None
        label = message[len(prefix):].partition(":")[0]
    return label if label in planet_labels else None


def _planet_event_category(
    message: str,
    production_before: int,
    production_after: int,
) -> str:
    if (
        message.startswith("Strong economy on ")
        and production_after > production_before
    ):
        return "production_increased"
    if (
        message.startswith("Morale falls on ")
        and production_after < production_before
    ):
        return "production_decreased"
    if message.startswith("Residents of "):
        return "ownership_changed"
    return "other"


def token_matches(provided: str, expected: str | None) -> bool:
    return bool(expected) and hmac.compare_digest(provided.encode('utf-8'), expected.encode('utf-8'))


def create_app(
    *,
    games: dict[str, WebGame] | None = None,
    access_code: str | None = None,
    storage_path: Path | None = None,
    admin_code: str | None = None,
) -> Flask:
    """Create the web app; injectable storage keeps API tests isolated."""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 16_384
    app.config["WEB_GAMES"] = {} if games is None else games
    if storage_path is not None:
        if games is not None:
            raise ValueError("Use either injected games or persistent storage")
        app.config["WEB_GAMES"] = GameStore(storage_path, WebGame, PlanetEvent)
    app.config["GAME_LOCK"] = threading.RLock()
    app.config["ACCESS_CODE"] = (
        os.environ.get("GC_WEB_ACCESS_CODE") if access_code is None else access_code
    )

    app.config['ADMIN_CODE'] = os.environ.get('GC_WEB_ADMIN_CODE', '') if admin_code is None else admin_code
    app.config['CREATION_RATE_LIMIT'] = int(os.environ.get('GC_CREATION_RATE_LIMIT', '5'))
    app.config['MAX_ROOMS_PER_CLIENT'] = int(os.environ.get('GC_MAX_ROOMS_PER_CLIENT', '10'))
    if not 1 <= app.config['CREATION_RATE_LIMIT'] <= 1000 or not 1 <= app.config['MAX_ROOMS_PER_CLIENT'] <= MAX_ACTIVE_GAMES:
        raise ValueError("Invalid room creation limits")
    for key in ('ACCESS_CODE', 'ADMIN_CODE'):
        value = app.config[key]
        if value and (not isinstance(value, str) or not value.isascii() or len(value) > 256):
            raise ValueError(f"{key} must contain at most 256 ASCII characters")
    if app.config['ADMIN_CODE'] and len(app.config['ADMIN_CODE']) < 16:
        raise ValueError("Administrator code must contain at least 16 characters")
    creation_attempts = OrderedDict()

    @app.before_request
    def require_access_code():
        limits = {'X-Player-ID': 1, 'X-Game-Code': 32, 'X-Host-Token': 32,
                  'X-Seat-Token': 32, 'X-Access-Code': 256, 'X-Admin-Code': 256}
        for header, limit in limits.items():
            value = request.headers.get(header, '')
            if len(value) > limit or not value.isascii():
                return jsonify(error="Malformed authentication header."), 400
        player_id = request.headers.get('X-Player-ID')
        if player_id is not None and (len(player_id) != 1 or player_id not in '0123456'):
            return jsonify(error="Invalid player ID."), 400
        if request.path.startswith("/api/") and request.path != "/api/config":
            expected = app.config["ACCESS_CODE"]
            if expected and not token_matches(
                request.headers.get("X-Access-Code", ""), expected
            ):
                return jsonify(error="A valid server access code is required."), 401
        return None

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'"
        )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def active_players(engine: GalacticConquest) -> list[int]:
        owners = {planet.owner for planet in engine.planets.values()}
        return [player.id for player in engine.players if player.id in owners]

    def active_player_id(session: WebGame) -> int | None:
        engine = session.engine
        if (
            not session.started
            or engine.is_finished()
            or engine.is_transit_phase()
            or not session.turn_order
        ):
            return None
        return session.turn_order[session.turn_order_index]

    def viewer_player_id(session: WebGame) -> int | None:
        if session.play_mode == "shared_screen" and not token_matches(
            request.headers.get('X-Host-Token', ''), session.host_token
        ):
            return None
        raw_player_id = request.headers.get("X-Player-ID")
        if raw_player_id is None:
            return (
                active_player_id(session)
                if session.play_mode == "shared_screen"
                else None
            )
        if not raw_player_id.isdecimal():
            return None
        player_id = int(raw_player_id)
        if (
            player_id not in {player.id for player in session.engine.players}
            or player_id in session.engine.computer_players
        ):
            return None
        if session.play_mode == "multiple_devices":
            expected = session.seat_tokens.get(player_id)
            if expected is None or not token_matches(
                expected, request.headers.get("X-Seat-Token", "")
            ):
                return None
        return player_id

    def advance_player_turn(session: WebGame) -> None:
        engine = session.engine
        current_player = session.turn_order[session.turn_order_index]
        if current_player not in engine.computer_players:
            session.turn_durations.append(max(0, time.time() - session.turn_started_at))
        session.turn_durations = session.turn_durations[-7000:]
        touch_turn(session)
        session.turn_order_index += 1
        if session.turn_order_index < len(session.turn_order):
            return

        previous_planet_state = {
            label: planet.production
            for label, planet in engine.planets.items()
        }
        before_round = engine.to_dict()
        round_messages = engine.resolve_round(record_battles=True)
        record_round(session, before_round)
        for message in round_messages:
            label = _planet_event_label(message, set(engine.planets))
            if label is not None:
                planet = engine.planets[label]
                session.planet_events.append(
                    PlanetEvent(
                        id=session.next_planet_event_id,
                        planet=label,
                        message=message,
                        category=_planet_event_category(
                            message,
                            previous_planet_state[label],
                            planet.production,
                        ),
                    )
                )
                session.next_planet_event_id += 1
        session.ticker_messages.extend(
            message
            for message in round_messages
            if message in PUBLIC_TICKER_MESSAGES
        )
        session.ticker_messages = session.ticker_messages[-20:]
        session.turn_order = (
            active_players(engine) if not engine.is_finished() else []
        )
        session.turn_order_index = 0
        if engine.is_transit_phase():
            session.turn_order = []

    def play_computer_turns(session: WebGame) -> None:
        engine = session.engine
        while (
            session.turn_order
            and not engine.is_finished()
            and not engine.is_transit_phase()
        ):
            player_id = session.turn_order[session.turn_order_index]
            skill = engine.computer_players.get(player_id)
            if skill is None:
                return
            computer_turn(engine, player_id, skill)
            advance_player_turn(session)

    def purge_expired() -> None:
        now = time.time()
        games_store: dict[str, WebGame] = app.config["WEB_GAMES"]
        expired = [
            code
            for code, session in games_store.items()
            if now - session.last_access > GAME_TTL_SECONDS
        ]
        for code in expired:
            del games_store[code]

    def find_game() -> WebGame | None:
        code = request.headers.get("X-Game-Code", "")
        if not GAME_CODE_PATTERN.fullmatch(code):
            return None
        session = app.config["WEB_GAMES"].get(code)
        if session is None:
            return None
        if time.time() - session.last_access > GAME_TTL_SECONDS:
            del app.config["WEB_GAMES"][code]
            return None
        session.last_access = time.time()
        request.environ.setdefault("gc-dirty", set()).add(code)
        limit = session.settings.get("turnSeconds", 0)
        if (limit and active_player_id(session) is not None
                and time.time() - session.turn_started_at >= limit
                and session.settings.get("absentPolicy") != "pause"):
            player_id = active_player_id(session)
            if session.settings.get("absentPolicy") == "computer":
                computer_turn(session.engine, player_id, "medium")
            session.timed_out.append(dict(playerId=player_id, round=session.engine.turn))
            session.timed_out = session.timed_out[-100:]
            advance_player_turn(session)
            play_computer_turns(session)
        return session

    def json_object() -> dict[str, Any] | None:
        if not request.is_json:
            return None
        value = request.get_json(silent=True)
        return value if isinstance(value, dict) else None

    def serialize_state(
        session: WebGame,
        viewer_id: int | None,
    ) -> dict[str, Any]:
        engine = session.engine
        finished = engine.is_finished()
        transit = engine.is_transit_phase()
        active_id = active_player_id(session)

        if viewer_id is None and (
            finished or (session.play_mode == "shared_screen" and transit)
        ):
            discovered = set().union(*engine.discovered_planets.values())
        else:
            discovered = engine.discovered_planets.get(viewer_id, set())

        if viewer_id is not None and engine.config.teams is not None:
            discovered = set().union(*(labels for player_id, labels in engine.discovered_planets.items()
                if engine.allied(player_id, viewer_id)))

        for player_id, labels in engine.discovered_planets.items():
            initial_by_planet = session.initial_production_by_player.setdefault(
                player_id, {}
            )
            for label in labels:
                initial_by_planet.setdefault(label, engine.planets[label].production)

        planets = []
        for planet in engine.planets.values():
            item: dict[str, Any] = {
                "label": planet.label,
                "x": planet.x,
                "y": planet.y,
                "known": planet.label in discovered,
                "ownerId": planet.owner,
                "ownerName": engine.player(planet.owner).name if planet.owner is not None else None,
                "ownerColor": engine.player(planet.owner).color if planet.owner is not None else None,
            }
            if planet.label in discovered:
                if active_id is None:
                    initial_production = planet.production
                    for initial_by_planet in (
                        session.initial_production_by_player.values()
                    ):
                        if planet.label in initial_by_planet:
                            initial_production = initial_by_planet[planet.label]
                            break
                else:
                    initial_production = session.initial_production_by_player.get(
                        viewer_id, {}
                    ).get(planet.label, planet.production)
                owner = engine.player(planet.owner) if planet.owner is not None else None
                item.update(
                    ownerId=planet.owner,
                    ownerName=owner.name if owner else None,
                    ownerColor=owner.color if owner else None,
                    ships=planet.ships,
                    production=planet.production,
                    initialProduction=initial_production,
                    killPercent=planet.kill_pct,
                )
                item["events"] = [
                    {
                        "id": event.id,
                        "message": event.message,
                        "type": event.category,
                    }
                    for event in session.planet_events
                    if viewer_id is not None
                    and event.planet == planet.label
                    and viewer_id not in event.acknowledged_by
                ]
            planets.append(item)

        if finished or transit:
            visible_fleets = engine.fleets
        elif viewer_id is None:
            visible_fleets = []
        else:
            visible_fleets = [
                fleet for fleet in engine.fleets if engine.allied(fleet.owner, viewer_id)
            ]
        fleets = []
        for fleet in visible_fleets:
            travel_time = engine.travel_time(fleet.origin, fleet.destination)
            progress = min(
                1.0,
                max(0.0, (travel_time - fleet.turns_left) / travel_time),
            )
            fleets.append(
                {
                    "ownerId": fleet.owner,
                    "ownerName": engine.player(fleet.owner).name,
                    "ownerColor": engine.player(fleet.owner).color,
                    "origin": fleet.origin,
                    "destination": fleet.destination,
                    "ships": fleet.ships,
                    "turnsLeft": fleet.turns_left,
                    "progress": progress,
                    "showShip": viewer_id is not None and fleet.owner == viewer_id,
                }
            )
        state: dict[str, Any] = {
            "status": "lobby" if not session.started else "finished" if finished else "transit" if transit else "playing",
            "isHost": token_matches(request.headers.get("X-Host-Token", ""), session.host_token),
            "canStart": all(player.id in session.seat_tokens for player in engine.players
                            if player.id not in engine.computer_players),
            "playMode": session.play_mode,
            "name": session.name,
            "turn": engine.turn,
            "maxTurns": engine.config.turns,
            "eventsEnabled": engine.config.events,
            "activePlayerId": active_id,
            "viewerPlayerId": viewer_id,
            "empire": None,
            "players": [
                {
                    "id": player.id,
                    "name": player.name,
                    "color": player.color,
                    "team": engine.team(player.id),
                    "computerSkill": engine.computer_players.get(player.id),
                    "ready": player.id in session.seat_tokens or player.id in engine.computer_players,
                }
                for player in engine.players
            ],
            "planets": planets,
            "fleets": fleets,
            "tickerMessages": session.ticker_messages[-10:],
        }
        if viewer_id is not None:
            score = next(
                score for score in engine.scores() if score.player_id == viewer_id
            )
            player = engine.player(viewer_id)
            state["empire"] = {
                "name": player.name,
                "color": player.color,
                "planets": score.planets,
                "ships": score.ships_on_planets,
                "transit": score.ships_in_transit,
                "production": score.production,
                "killPercent": round(score.average_kill_pct, 1),
            }
        if finished:
            state["finalScores"] = [
                {
                    "name": engine.player(score.player_id).name,
                    "color": engine.player(score.player_id).color,
                    "planets": score.planets,
                    "shipsOnPlanets": score.ships_on_planets,
                    "shipsInTransit": score.ships_in_transit,
                    "production": score.production,
                    "killPercent": round(score.average_kill_pct, 1),
                    "value": score.value,
                }
                for score in engine.scores()
            ]
        state.update(
            settings=session.settings,
            turnDeadline=(session.turn_started_at + session.settings.get("turnSeconds", 0)
                          if active_id is not None and session.settings.get("turnSeconds") else None),
            reports=session.reports.get(str(viewer_id), []) if viewer_id is not None else [],
            achievements=achievements(engine, viewer_id),
            chat=[m for m in session.chat if viewer_id is not None and (
                m['audience'] == 'everyone' or m['sender'] == viewer_id
                or m['audience'] == str(viewer_id)
                or (m['audience'] == 'team' and viewer_id in m.get('recipients', [])))],
            allianceOffers=[offer for offer in session.alliance_offers if viewer_id in offer],
            rematchAvailable=finished and viewer_id is not None,
            replay=session.replay if finished else [],
            winningTeam=engine.winning_team() if finished else None,
            teamScores=[dict(team=team, value=sum(score.value for score in engine.scores()
                          if engine.team(score.player_id) == team))
                        for team in sorted({engine.team(p.id) for p in engine.players})] if finished else [],
        )
        return state

    def error_response(message: str, status: int = 400):
        return jsonify(error=message), status

    @app.get("/")
    def index():
        return send_from_directory(WEB_ROOT, "index.html")

    @app.get("/static/<path:filename>")
    def static_file(filename: str):
        return send_from_directory(WEB_ROOT, filename)

    @app.get("/api/config")
    def web_config():
        return jsonify(requiresAccessCode=bool(app.config["ACCESS_CODE"]))

    @app.post("/api/access-check")
    def access_check():
        return "", 204

    @app.post("/api/games")
    def create_game():
        payload = json_object()
        if payload is None:
            return error_response("Send game settings as a JSON object.")
        creator_key = hashlib.sha256((request.remote_addr or 'unknown').encode()).hexdigest()
        with app.config['GAME_LOCK']:
            now = time.monotonic()
            attempts = creation_attempts.setdefault(creator_key, deque())
            creation_attempts.move_to_end(creator_key)
            while len(creation_attempts) > 4096:
                creation_attempts.popitem(last=False)
            while attempts and now - attempts[0] >= 60:
                attempts.popleft()
            if len(attempts) >= app.config['CREATION_RATE_LIMIT']:
                response = jsonify(error="Too many game creation attempts. Try again in a minute.")
                response.headers['Retry-After'] = '60'
                return response, 429
            attempts.append(now)
        if set(payload) - {
            "players",
            "planets",
            "turns",
            "events",
            "eventLevel",
            "computerPlayers",
            "playMode",
            "name", "teams", "layout", "victory", "turnSeconds", "absentPolicy", "weeklyChallenge",
        }:
            return error_response("Game settings contain an unsupported field.")

        if type(payload.get("weeklyChallenge", False)) is not bool:
            return error_response("Weekly challenge must be boolean.")
        challenge = week_key() if payload.get("weeklyChallenge") else None
        if challenge:
            payload = {**payload, 'players': 2, 'planets': 20, 'turns': 20,
                'events': False, 'computerPlayers': [None, 'high'], 'teams': None,
                'layout': 'balanced', 'victory': 'score', 'turnSeconds': 0}
        turn_seconds = payload.get("turnSeconds", 0)
        absent_policy = payload.get("absentPolicy", "pause")
        if type(turn_seconds) is not int or turn_seconds not in (0, 60, 300, 900, 86400):
            return error_response("Turn timer must be off, 1, 5, 15 minutes, or 24 hours.")
        if absent_policy not in ("pause", "skip", "computer"):
            return error_response("Absent policy must be pause, skip, or computer.")
        name = payload.get("name", "")
        if not isinstance(name, str):
            return error_response("Game name must be text.")
        name = name.strip()
        if len(name) > 60 or (name and not name.isprintable()):
            return error_response("Game name must be at most 60 characters and contain no control characters.")
        join_name = name.casefold() if name else None
        name = name or "Galactic Conquest"
        players = payload.get("players", 2)
        planets = payload.get("planets", 20)
        turns = payload.get("turns", 20)
        events = payload.get("events", True)
        event_level = payload.get("eventLevel", "medium")
        play_mode = payload.get("playMode", "shared_screen")
        if (
            type(players) is not int
            or type(planets) is not int
            or type(turns) is not int
            or type(events) is not bool
            or not isinstance(event_level, str)
            or not isinstance(play_mode, str)
        ):
            return error_response("Game settings have invalid types.")
        if play_mode not in {"shared_screen", "multiple_devices"}:
            return error_response(
                "Play mode must be shared_screen or multiple_devices."
            )
        if not 2 <= players <= 7:
            return error_response("players must be between 2 and 7")
        raw_computer_players = payload.get("computerPlayers", [None] * players)
        if (
            not isinstance(raw_computer_players, list)
            or len(raw_computer_players) != players
            or any(
                skill is not None
                and (
                    not isinstance(skill, str)
                    or skill.lower() not in COMPUTER_SKILLS
                )
                for skill in raw_computer_players
            )
        ):
            return error_response(
                "Computer players must contain one null or valid skill per player."
            )
        computer_skills = [
            skill.lower() if isinstance(skill, str) else None
            for skill in raw_computer_players
        ]
        if all(skill is not None for skill in computer_skills):
            return error_response("At least one player must be human.")
        if turns > 1_000:
            return error_response("Player turns cannot exceed 1000.")
        chance = EVENT_LEVELS.get(event_level)
        if chance is None:
            return error_response("Event level must be low, medium, or high.")
        config = GameConfig(
            players=players,
            planets=planets,
            turns=turns,
            events=events,
            event_chance=chance,
            teams=payload.get("teams"), layout=payload.get("layout", "random"),
            victory=payload.get("victory", "score"),
            seed=sum((i+1)*ord(c) for i, c in enumerate(challenge)) if challenge else None,
        )
        try:
            names = [
                f"Computer ({skill.title()})"
                if skill is not None
                else f"Player {player_id + 1}"
                for player_id, skill in enumerate(computer_skills)
            ]
            engine = GalacticConquest.new(config, names)
        except GameError as exc:
            return error_response(str(exc))
        engine.computer_players = {
            player_id: skill
            for player_id, skill in enumerate(computer_skills)
            if skill is not None
        }
        creator_id = next(
            player_id
            for player_id, skill in enumerate(computer_skills)
            if skill is None
        )

        with app.config["GAME_LOCK"]:
            purge_expired()
            games_store: dict[str, WebGame] = app.config["WEB_GAMES"]
            if sum(s.creator_key == creator_key for s in games_store.values()) >= app.config['MAX_ROOMS_PER_CLIENT']:
                return error_response("This client has reached its room quota. Delete an owned room first.", 429)
            if len(games_store) >= MAX_ACTIVE_GAMES:
                return error_response(
                    "The server has reached its active-game limit; try again later.",
                    503,
                )
            if join_name is not None and any(
                session.join_name == join_name for session in games_store.values()
            ):
                return error_response("That game name is already in use. Choose another name.", 409)
            code = secrets.token_urlsafe(24)
            session = WebGame(
                engine,
                active_players(engine),
                play_mode=play_mode,
                name=name,
                join_name=join_name,
                started=play_mode != "multiple_devices",
                creator_key=creator_key,
                settings=dict(turnSeconds=turn_seconds, absentPolicy=absent_policy,
                              challenge=challenge, teams=config.teams, layout=config.layout, victory=config.victory),
            )
            record_snapshot(session)
            if session.started:
                play_computer_turns(session)
            games_store[code] = session
            request.environ.setdefault("gc-dirty", set()).add(code)
        state = serialize_state(session, creator_id if session.started else None)
        state["isHost"] = True
        return jsonify(code=code, hostToken=session.host_token, state=state), 201

    @app.post("/api/games/join")
    def join_game():
        payload = json_object()
        if payload is None or set(payload) != {"identifier"}:
            return error_response("Enter a game name or code.")
        identifier = payload["identifier"]
        if not isinstance(identifier, str):
            return error_response("Game name or code must be text.")
        identifier = identifier.strip()
        if not identifier or len(identifier) > 60 or not identifier.isprintable():
            return error_response("Enter a valid game name or code (at most 60 characters).")
        with app.config["GAME_LOCK"]:
            purge_expired()
            games_store = app.config["WEB_GAMES"]
            code = identifier if identifier in games_store else next(
                (code for code, session in games_store.items()
                 if session.join_name == identifier.casefold()), None
            )
            if code is None:
                return error_response("Game name or code was not found, or the game has expired.", 404)
            games_store[code].last_access = time.time()
            request.environ.setdefault("gc-dirty", set()).add(code)
            return jsonify(code=code)

    @app.get("/api/game")
    def game_state():
        with app.config["GAME_LOCK"]:
            session = find_game()
            if session is None:
                return error_response("Game code is invalid or the game has expired.", 404)
            return jsonify(serialize_state(session, viewer_player_id(session)))

    @app.post("/api/game/player")
    def choose_player_name():
        payload = json_object()
        if payload is None or set(payload) != {"playerId", "name"}:
            return error_response("Choose a player seat and enter your name.")
        player_id, name = payload["playerId"], payload["name"]
        if type(player_id) is not int or not isinstance(name, str):
            return error_response("Player seat and name have invalid types.")
        name = name.strip()
        if not name or len(name) > 20 or not name.isprintable():
            return error_response("Player name must be 1–20 characters without control characters.")
        with app.config["GAME_LOCK"]:
            session = find_game()
            if session is None:
                return error_response("Game was not found.", 404)
            if session.started:
                return error_response("Player names can only be chosen before the game starts.", 409)
            engine = session.engine
            if player_id not in range(len(engine.players)) or player_id in engine.computer_players:
                return error_response("Choose a human player seat.")
            token = request.headers.get("X-Seat-Token", "")
            existing_token = session.seat_tokens.get(player_id)
            if existing_token and not token_matches(existing_token, token):
                return error_response("That seat has already been chosen by another player.", 409)
            if any(p.id != player_id and p.name.casefold() == name.casefold()
                   for p in engine.players):
                return error_response("That player name is already in use.", 409)
            # A browser may move its reservation to another available seat.
            for previous_id, previous_token in list(session.seat_tokens.items()):
                if previous_id != player_id and token_matches(previous_token, token):
                    del session.seat_tokens[previous_id]
                    engine.player(previous_id).name = f"Player {previous_id + 1}"
            seat_token = existing_token or secrets.token_urlsafe(24)
            session.seat_tokens[player_id] = seat_token
            engine.player(player_id).name = name
            if all(p.id in session.seat_tokens or p.id in engine.computer_players
                   for p in engine.players):
                session.started = True
                touch_turn(session)
                play_computer_turns(session)
            return jsonify(seatToken=seat_token, playerId=player_id)

    @app.post("/api/game/rename")
    def rename_player():
        payload = json_object()
        if payload is None or set(payload) != {"name"} or not isinstance(payload['name'], str):
            return error_response("Enter your new player name.")
        name = payload['name'].strip()
        if not name or len(name) > 20 or not name.isprintable():
            return error_response("Player name must be 1–20 characters without control characters.")
        with app.config['GAME_LOCK']:
            session = find_game()
            if session is None:
                return error_response("Game was not found.", 404)
            viewer = viewer_player_id(session)
            if viewer is None:
                return error_response("Use your reserved seat or private rejoin link to change your name.", 403)
            if any(p.id != viewer and p.name.casefold() == name.casefold() for p in session.engine.players):
                return error_response("That player name is already in use.", 409)
            session.engine.player(viewer).name = name
            return jsonify(serialize_state(session, viewer))

    @app.post("/api/game/start")
    def start_game():
        with app.config["GAME_LOCK"]:
            session = find_game()
            if session is None:
                return error_response("Game was not found.", 404)
            if not token_matches(request.headers.get("X-Host-Token", ""), session.host_token):
                return error_response("Only the creator can start the game.", 403)
            if session.started:
                return error_response("The game has already started.", 409)
            if any(p.id not in session.seat_tokens for p in session.engine.players
                   if p.id not in session.engine.computer_players):
                return error_response("Every human player must choose a seat and name first.", 409)
            session.started = True
            play_computer_turns(session)
            return jsonify(serialize_state(session, viewer_player_id(session)))

    @app.post("/api/game/events/acknowledge")
    def acknowledge_planet_event():
        payload = json_object()
        if payload is None or set(payload) != {"eventId", "playerId"}:
            return error_response("An event acknowledgement requires eventId and playerId.")
        event_id, player_id = payload["eventId"], payload["playerId"]
        if type(event_id) is not int or type(player_id) is not int:
            return error_response("Event and player IDs must be integers.")

        with app.config["GAME_LOCK"]:
            session = find_game()
            if session is None:
                return error_response("Game code is invalid or the game has expired.", 404)
            engine = session.engine
            if not session.started:
                return error_response("The game has not started yet.", 409)
            if engine.is_finished() or engine.is_transit_phase() or not session.turn_order:
                return error_response("Planet events can only be acknowledged during a player turn.", 409)
            active_player_id = session.turn_order[session.turn_order_index]
            viewer_id = viewer_player_id(session)
            if player_id != active_player_id or viewer_id != player_id:
                return error_response("It is no longer this player's turn.", 409)
            planet_event = next(
                (event for event in session.planet_events if event.id == event_id),
                None,
            )
            if (
                planet_event is None
                or planet_event.planet
                not in engine.discovered_planets.get(active_player_id, set())
            ):
                return error_response("Planet event was not found.", 404)
            if planet_event.category in {
                "production_increased",
                "production_decreased",
            }:
                return error_response(
                    "Production changes remain highlighted and cannot be acknowledged.",
                    409,
                )
            planet_event.acknowledged_by.add(active_player_id)
            return jsonify(serialize_state(session, viewer_id))

    @app.post("/api/game/orders")
    def issue_order():
        payload = json_object()
        if payload is None or set(payload) != {"origin", "destination", "ships"}:
            return error_response(
                "An order requires origin, destination, and ships."
            )
        origin, destination, ships = (
            payload["origin"],
            payload["destination"],
            payload["ships"],
        )
        if (
            not isinstance(origin, str)
            or not isinstance(destination, str)
            or type(ships) is not int
        ):
            return error_response("Order values have invalid types.")

        with app.config["GAME_LOCK"]:
            session = find_game()
            if session is None:
                return error_response("Game code is invalid or the game has expired.", 404)
            engine = session.engine
            if not session.started:
                return error_response("The game has not started yet.", 409)
            if engine.is_finished() or engine.is_transit_phase():
                return error_response("Fleet orders are not available right now.", 409)
            player_id = session.turn_order[session.turn_order_index]
            viewer_id = viewer_player_id(session)
            if viewer_id != player_id:
                return error_response("Only the active player can issue fleet orders.", 409)
            if player_id in engine.computer_players:
                return error_response(
                    "Computer players take their own turns automatically.", 409
                )
            try:
                engine.issue_order(player_id, origin, destination, ships)
            except GameError as exc:
                return error_response(str(exc))
            return jsonify(serialize_state(session, viewer_id))

    @app.post("/api/game/end-turn")
    def end_turn():
        with app.config["GAME_LOCK"]:
            session = find_game()
            if session is None:
                return error_response("Game code is invalid or the game has expired.", 404)
            engine = session.engine
            if not session.started:
                return error_response("The game has not started yet.", 409)
            if engine.is_finished():
                return error_response("The game is already over.", 409)
            viewer_id = viewer_player_id(session)
            if engine.is_transit_phase():
                if (session.play_mode == "multiple_devices" and viewer_id is None) or (
                    session.play_mode == "shared_screen" and not token_matches(request.headers.get('X-Host-Token', ''), session.host_token)
                ):
                    return error_response("Choose a player seat before advancing transit.", 409)
            elif viewer_id != active_player_id(session):
                return error_response("Only the active player can end their turn.", 409)
            if engine.is_transit_phase():
                before_round = engine.to_dict()
                engine.resolve_transit_round(record_battles=True)
                record_round(session, before_round)
                if engine.is_finished():
                    session.turn_order = []
                    session.turn_order_index = 0
            else:
                advance_player_turn(session)
                play_computer_turns(session)
            return jsonify(serialize_state(session, viewer_player_id(session)))

    def participant(session):
        viewer = viewer_player_id(session)
        return viewer

    @app.post("/api/game/upgrade")
    def upgrade_planet():
        payload = json_object()
        if payload is None or set(payload) != {"planet", "kind"}:
            return error_response("Choose a planet and upgrade.")
        if not isinstance(payload['planet'], str) or payload['kind'] not in ("production", "defense"):
            return error_response("Invalid upgrade.")
        with app.config['GAME_LOCK']:
            session = find_game()
            if session is None: return error_response("Game not found.", 404)
            viewer = participant(session)
            if viewer is None or viewer != active_player_id(session):
                return error_response("Upgrades require your active turn.", 409)
            try: planet = session.engine.planet(payload['planet'])
            except GameError as exc: return error_response(str(exc))
            if planet.owner != viewer: return error_response("Choose your own planet.", 409)
            kind = payload['kind']
            attribute, increment, cap = ('production', 1, 12) if kind == 'production' else ('kill_pct', 5, 85)
            if planet.ships < 20 or getattr(planet, attribute) >= cap:
                return error_response("Upgrade requires 20 stationed ships and room below the cap.", 409)
            planet.ships -= 20
            setattr(planet, attribute, min(cap, getattr(planet, attribute)+increment))
            return jsonify(serialize_state(session, viewer))

    @app.post("/api/game/chat")
    def send_chat():
        payload = json_object()
        if payload is None or set(payload) != {'message', 'audience'}:
            return error_response("Choose a recipient and message.")
        message, audience = payload['message'], payload['audience']
        if not isinstance(message, str) or not message.strip() or len(message) > 500 or not message.isprintable():
            return error_response("Messages must be 1–500 printable characters.")
        if not isinstance(audience, str): return error_response("Invalid recipient.")
        with app.config['GAME_LOCK']:
            session = find_game()
            if session is None: return error_response("Game not found.", 404)
            viewer = participant(session)
            if viewer is None: return error_response("Reserve a player seat first.", 403)
            if audience not in ('everyone', 'team') and audience not in {str(p.id) for p in session.engine.players}:
                return error_response("Invalid recipient.")
            session.chat.append(dict(sender=viewer, name=session.engine.player(viewer).name,
                audience=audience, message=message.strip(), at=time.time(),
                recipients=[p.id for p in session.engine.players if session.engine.allied(p.id, viewer)] if audience == 'team' else []))
            session.chat = session.chat[-100:]
            return jsonify(serialize_state(session, viewer))

    @app.post("/api/game/alliance")
    def negotiate_alliance():
        payload = json_object()
        if payload is None or set(payload) != {'playerId'} or type(payload['playerId']) is not int:
            return error_response("Choose another player.")
        with app.config['GAME_LOCK']:
            session = find_game()
            if session is None: return error_response("Game not found.", 404)
            viewer, target = participant(session), payload['playerId']
            game = session.engine
            if viewer is None or not session.started or game.is_finished() or game.is_transit_phase():
                return error_response("Alliances require an active campaign and a reserved seat.", 409)
            if target not in range(len(game.players)) or target in game.computer_players or game.allied(viewer, target):
                return error_response("Choose another human opponent.")
            teams = [game.team(p.id) for p in game.players]
            living_teams = {game.team(p.owner) for p in game.planets.values() if p.owner is not None}
            if len(living_teams) < 3 or teams[viewer] not in living_teams or teams[target] not in living_teams:
                return error_response("At least one opposing team must remain.", 409)
            if [target, viewer] in session.alliance_offers:
                old, new = teams[target], teams[viewer]
                game.config.teams = [new if team == old else team for team in teams]
                session.settings['teams'] = game.config.teams
                session.alliance_offers = [offer for offer in session.alliance_offers
                                           if not game.allied(*offer)]
            elif [viewer, target] not in session.alliance_offers:
                session.alliance_offers.append([viewer, target])
            return jsonify(serialize_state(session, viewer))

    @app.post("/api/game/rematch")
    def rematch():
        with app.config['GAME_LOCK']:
            session = find_game()
            if session is None: return error_response("Game not found.", 404)
            viewer = participant(session)
            if viewer is None or not session.engine.is_finished():
                return error_response("Rematches require a finished game and your reserved seat.", 409)
            games_store = app.config['WEB_GAMES']
            purge_expired()
            if session.rematch_code not in games_store:
                if len(games_store) >= MAX_ACTIVE_GAMES: return error_response("Server game limit reached.", 503)
                if sum(s.creator_key == session.creator_key for s in games_store.values()) >= app.config['MAX_ROOMS_PER_CLIENT']:
                    return error_response("Room quota reached. Delete an owned room before creating a rematch.", 429)
                config = copy.deepcopy(session.engine.config)
                if not session.settings.get('challenge'): config.seed = None
                engine = GalacticConquest.new(config, [p.name for p in session.engine.players])
                engine.computer_players = dict(session.engine.computer_players)
                code = secrets.token_urlsafe(24)
                next_game = WebGame(engine, active_players(engine), play_mode=session.play_mode,
                    name=(session.name[:40] + ' — rematch ' + code[:6]),
                    join_name=(session.name[:40] + ' — rematch ' + code[:6]).casefold(),
                    host_token=session.host_token, creator_key=session.creator_key,
                    seat_tokens=dict(session.seat_tokens), settings=copy.deepcopy(session.settings))
                record_snapshot(next_game)
                games_store[code] = next_game
                request.environ.setdefault("gc-dirty", set()).add(code)
                session.rematch_code = code
                play_computer_turns(next_game)
            code = session.rematch_code
            result = dict(code=code, playerId=viewer, seatToken=games_store[code].seat_tokens.get(viewer))
            if token_matches(request.headers.get('X-Host-Token', ''), session.host_token):
                result['hostToken'] = games_store[code].host_token
            return jsonify(result)

    @app.get("/api/challenges")
    def challenges():
        week = request.args.get('week', week_key())
        if re.fullmatch(r"[0-9]{4}-W(?:0[1-9]|[1-4][0-9]|5[0-3])", week) is None:
            return error_response("Choose a valid ISO challenge week.")
        with app.config['GAME_LOCK']:
            purge_expired()
            rows = []
            for session in app.config['WEB_GAMES'].values():
                if session.settings.get('challenge') == week and session.engine.is_finished():
                    for score in session.engine.scores():
                        if score.player_id not in session.engine.computer_players:
                            rows.append(dict(name=session.engine.player(score.player_id).name, score=score.value))
            best = {}
            for row in rows:
                key = row['name'].casefold()
                if key not in best or row['score'] > best[key]['score']:
                    best[key] = row
            return jsonify(week=week, leaderboard=sorted(best.values(), key=lambda r: r['score'], reverse=True)[:20])

    @app.delete("/api/game")
    def delete_owned_game():
        with app.config['GAME_LOCK']:
            session = find_game()
            if session is None:
                return error_response("Game not found.", 404)
            if not token_matches(request.headers.get('X-Host-Token', ''), session.host_token):
                return error_response("Only the creator can delete this game.", 403)
            del app.config['WEB_GAMES'][request.headers['X-Game-Code']]
            return '', 204

    @app.delete("/api/admin/games/<code>")
    def delete_admin_game(code):
        if not token_matches(request.headers.get('X-Admin-Code', ''), app.config['ADMIN_CODE']):
            return error_response("Administrator access required.", 403)
        with app.config['GAME_LOCK']:
            if code not in app.config['WEB_GAMES']:
                return error_response("Game not found.", 404)
            del app.config['WEB_GAMES'][code]
            return '', 204

    @app.get("/api/metrics")
    def metrics():
        with app.config['GAME_LOCK']:
            sessions = list(app.config['WEB_GAMES'].values())
            durations = [duration for s in sessions for duration in s.turn_durations]
            return jsonify(games=len(sessions), started=sum(s.started for s in sessions),
                completed=sum(s.engine.is_finished() for s in sessions),
                rematches=sum(s.rematch_code is not None for s in sessions),
                averageTurnSeconds=sum(durations)/len(durations) if durations else 0)

    @app.after_request
    def save_games(response):
        store = app.config['WEB_GAMES']
        if isinstance(store, GameStore):
            with app.config['GAME_LOCK']:
                store.sync(request.environ.get("gc-dirty", ()))
        return response

    return app


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Galactic Conquest web game.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data-file", type=Path, default=Path(os.environ.get("GC_DATA_FILE", ".gc-data/games.sqlite3")))
    args = parser.parse_args()
    if not 1 <= args.port <= 65_535:
        parser.error("--port must be between 1 and 65535")

    access_code = os.environ.get("GC_WEB_ACCESS_CODE")
    if not _is_loopback(args.host) and (
        access_code is None or len(access_code) < 16
    ):
        parser.error(
            "Remote binding requires GC_WEB_ACCESS_CODE with at least 16 characters."
        )

    from waitress import serve

    serve(create_app(access_code=access_code, storage_path=args.data_file), host=args.host, port=args.port, threads=4)


if __name__ == "__main__":
    main()
