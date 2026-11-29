"""Optional campaign features and durable, single-process server storage."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path

from .engine import GalacticConquest


class GameStore(dict):
    """SQLite snapshots; each response commits a consistent set of changed rooms."""

    def __init__(self, path: Path, session_type, event_type):
        super().__init__()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.encoded = {}
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS games (code TEXT PRIMARY KEY, state TEXT NOT NULL)")
            for code, encoded in db.execute("SELECT code, state FROM games"):
                data = json.loads(encoded)
                data['engine'] = GalacticConquest.from_dict(data['engine'])
                data['seat_tokens'] = {int(k): v for k, v in data['seat_tokens'].items()}
                data['initial_production_by_player'] = {int(k): v for k, v in data['initial_production_by_player'].items()}
                data['planet_events'] = [event_type(**{**e, 'acknowledged_by': set(e['acknowledged_by'])}) for e in data['planet_events']]
                self[code] = session_type(**data)
                self.encoded[code] = encoded
        os.chmod(self.path, 0o600)

    def sync(self, codes=None):
        selected = set(self) if codes is None else set(codes).intersection(self)
        removed = self.encoded.keys() - self.keys()
        if not selected and not removed:
            return
        next_encoded = dict(self.encoded)
        with sqlite3.connect(self.path) as db:
            for code in selected:
                session = self[code]
                data = {f.name: getattr(session, f.name) for f in fields(session)}
                data['engine'] = session.engine.to_dict()
                data['planet_events'] = [dict(id=e.id, planet=e.planet, message=e.message,
                    acknowledged_by=sorted(e.acknowledged_by), category=e.category) for e in session.planet_events]
                encoded = json.dumps(data, sort_keys=True)
                next_encoded[code] = encoded
                if self.encoded.get(code) != encoded:
                    db.execute("INSERT OR REPLACE INTO games VALUES (?, ?)", (code, encoded))
            for code in removed:
                db.execute("DELETE FROM games WHERE code = ?", (code,))
                del next_encoded[code]
        self.encoded = next_encoded


def week_key():
    year, week, _ = datetime.now(timezone.utc).date().isocalendar()
    return f'{year}-W{week:02d}'


def record_round(session, before):
    game = session.engine
    for player in game.players:
        owner_before = {p['label'] for p in before['planets'] if p['owner'] == player.id}
        owned = {p.label for p in game.planets.values() if p.owner == player.id}
        previous_stats = before['battle_statistics'][str(player.id)]
        losses = game.battle_statistics[player.id].ships_lost - previous_stats['ships_lost']
        production = sum(p.production for p in game.planets.values() if p.owner == player.id)
        old_production = sum(p['production'] for p in before['planets'] if p['owner'] == player.id)
        battles = [dict(planet=b.planet, won=b.attacker_won if b.attacker_id == player.id else not b.attacker_won,
                        attackers=b.attackers_initial, defenders=b.defenders_initial,
                        attackerSurvivors=b.attackers_remaining, defenderSurvivors=b.defenders_remaining)
                   for b in game.last_battles if player.id in (b.attacker_id, b.defender_id)]
        arrivals = [dict(origin=fleet['origin'], destination=fleet['destination'], ships=fleet['ships'])
                    for fleet in before['fleets'] if fleet['owner'] == player.id and fleet['turns_left'] <= 1]
        session.reports.setdefault(str(player.id), []).append(dict(
            round=before['turn'], captured=sorted(owned-owner_before), lost=sorted(owner_before-owned),
            shipsLost=losses, production=production, productionChange=production-old_production, battles=battles, arrivals=arrivals))
        session.reports[str(player.id)] = session.reports[str(player.id)][-30:]
    record_snapshot(session)


def record_snapshot(session):
    session.replay.append(dict(round=session.engine.turn,
        planets=[dict(label=p.label, ownerId=p.owner) for p in session.engine.planets.values()]))
    session.replay = session.replay[-1100:]


def achievements(game, viewer):
    if viewer is None:
        return []
    stats = game.battle_statistics[viewer]
    owned = sum(p.owner == viewer for p in game.planets.values())
    badges = []
    if stats.planets_captured: badges.append('First conquest')
    if stats.battles_won >= 5: badges.append('Veteran commander')
    if owned >= 5: badges.append('Five-world empire')
    if game.is_finished() and game.winning_team() == game.team(viewer): badges.append('Campaign victor')
    return badges


def touch_turn(session):
    session.turn_started_at = time.time()
