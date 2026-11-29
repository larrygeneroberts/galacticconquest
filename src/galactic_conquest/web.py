"""Small web server for the mobile-friendly Galactic Conquest interface."""

from __future__ import annotations

import argparse
import hmac
import ipaddress
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_from_directory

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
GAME_TTL_SECONDS = 24 * 60 * 60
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
    last_access: float = field(default_factory=time.monotonic)
    initial_production_by_player: dict[int, dict[str, int]] = field(
        default_factory=dict
    )
    play_mode: str = "shared_screen"
    name: str = "Galactic Conquest"
    join_name: str | None = None
    started: bool = True
    host_token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    seat_tokens: dict[int, str] = field(default_factory=dict)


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


def create_app(
    *,
    games: dict[str, WebGame] | None = None,
    access_code: str | None = None,
) -> Flask:
    """Create the web app; injectable storage keeps API tests isolated."""
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 16_384
    app.config["WEB_GAMES"] = {} if games is None else games
    app.config["GAME_LOCK"] = threading.RLock()
    app.config["ACCESS_CODE"] = (
        os.environ.get("GC_WEB_ACCESS_CODE") if access_code is None else access_code
    )

    @app.before_request
    def require_access_code():
        if request.path.startswith("/api/") and request.path != "/api/config":
            expected = app.config["ACCESS_CODE"]
            if expected and not hmac.compare_digest(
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
            if expected is None or not hmac.compare_digest(
                expected, request.headers.get("X-Seat-Token", "")
            ):
                return None
        return player_id

    def advance_player_turn(session: WebGame) -> None:
        engine = session.engine
        session.turn_order_index += 1
        if session.turn_order_index < len(session.turn_order):
            return

        previous_planet_state = {
            label: planet.production
            for label, planet in engine.planets.items()
        }
        round_messages = engine.resolve_round()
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
        now = time.monotonic()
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
        if time.monotonic() - session.last_access > GAME_TTL_SECONDS:
            del app.config["WEB_GAMES"][code]
            return None
        session.last_access = time.monotonic()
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
                        active_id, {}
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

        if finished or (
            viewer_id is None
            and session.play_mode == "shared_screen"
            and transit
        ):
            visible_fleets = engine.fleets
        elif viewer_id is None:
            visible_fleets = []
        else:
            visible_fleets = [
                fleet for fleet in engine.fleets if fleet.owner == viewer_id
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
            "isHost": hmac.compare_digest(request.headers.get("X-Host-Token", ""), session.host_token),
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
        if set(payload) - {
            "players",
            "planets",
            "turns",
            "events",
            "eventLevel",
            "computerPlayers",
            "playMode",
            "name",
        }:
            return error_response("Game settings contain an unsupported field.")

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
            )
            if session.started:
                play_computer_turns(session)
            games_store[code] = session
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
            games_store[code].last_access = time.monotonic()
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
            if existing_token and not hmac.compare_digest(existing_token, token):
                return error_response("That seat has already been chosen by another player.", 409)
            if any(p.id != player_id and p.name.casefold() == name.casefold()
                   for p in engine.players):
                return error_response("That player name is already in use.", 409)
            # A browser may move its reservation to another available seat.
            for previous_id, previous_token in list(session.seat_tokens.items()):
                if previous_id != player_id and hmac.compare_digest(previous_token, token):
                    del session.seat_tokens[previous_id]
                    engine.player(previous_id).name = f"Player {previous_id + 1}"
            seat_token = existing_token or secrets.token_urlsafe(24)
            session.seat_tokens[player_id] = seat_token
            engine.player(player_id).name = name
            if all(p.id in session.seat_tokens or p.id in engine.computer_players
                   for p in engine.players):
                session.started = True
                play_computer_turns(session)
            return jsonify(seatToken=seat_token, playerId=player_id)

    @app.post("/api/game/start")
    def start_game():
        with app.config["GAME_LOCK"]:
            session = find_game()
            if session is None:
                return error_response("Game was not found.", 404)
            if not hmac.compare_digest(request.headers.get("X-Host-Token", ""), session.host_token):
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
                if session.play_mode == "multiple_devices" and viewer_id is None:
                    return error_response("Choose a player seat before advancing transit.", 409)
            elif viewer_id != active_player_id(session):
                return error_response("Only the active player can end their turn.", 409)
            if engine.is_transit_phase():
                engine.resolve_transit_round()
                if engine.is_finished():
                    session.turn_order = []
                    session.turn_order_index = 0
            else:
                advance_player_turn(session)
                play_computer_turns(session)
            return jsonify(serialize_state(session, viewer_player_id(session)))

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

    serve(create_app(access_code=access_code), host=args.host, port=args.port, threads=4)


if __name__ == "__main__":
    main()
