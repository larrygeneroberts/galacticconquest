"""Computer-player strategy for Galactic Conquest."""

import math

from .engine import COMPUTER_SKILLS, Fleet, GameError, GalacticConquest, Planet


def computer_turn(game: GalacticConquest, player_id: int, skill: str) -> list[Fleet]:
    """Choose one fleet order using only this computer player's discovered information."""
    skill = skill.lower()
    if skill not in COMPUTER_SKILLS:
        raise GameError(f"computer skill must be one of: {', '.join(COMPUTER_SKILLS)}")
    sources = [
        planet
        for planet in game.planets.values()
        if planet.owner == player_id and planet.ships > 0
    ]
    targets = [planet for planet in game.planets.values() if not game.allied(planet.owner, player_id)]
    if not sources or not targets:
        return []

    def target_estimate(target: Planet) -> tuple[int, int]:
        if game.is_discovered(player_id, target.label):
            return target.ships, target.kill_pct
        return 18, 45

    if skill == "low":
        source = game.rng.choice(sources)
        target = game.rng.choice(targets)
        ships = max(1, source.ships // 2)
    elif skill == "medium":
        source = max(sources, key=lambda planet: (planet.ships, planet.production))
        target = min(
            targets,
            key=lambda planet: (
                target_estimate(planet)[0]
                * (1 + target_estimate(planet)[1] / max(1, source.kill_pct)),
                game.travel_time(source.label, planet.label),
            ),
        )
        ships = max(1, source.ships * 2 // 3)
    else:
        options: list[tuple[int, int, str, str]] = []
        for source in sources:
            reserve = max(5, source.production * 2)
            available = source.ships - reserve
            if available <= 0:
                continue
            for target in targets:
                defenders, defender_kill = target_estimate(target)
                required = max(1, math.ceil(
                    defenders * (1 + defender_kill / max(1, source.kill_pct)) * 1.05
                ))
                if required <= available:
                    options.append(
                        (
                            game.travel_time(source.label, target.label),
                            required,
                            target.label,
                            source.label,
                        )
                    )
        if not options:
            return []
        _, ships, target_label, source_label = min(options)
        source = game.planet(source_label)
        target = game.planet(target_label)

    return [game.issue_order(player_id, source.label, target.label, ships)]
