"""Human-readable game reports shared by the terminal and desktop interfaces."""

from .engine import BattleStatistics, GalacticConquest, Score


def strategy_summary(score: Score, statistics: BattleStatistics) -> str:
    net_expansion = statistics.planets_captured - statistics.planets_lost
    return (
        f"Expansion: {statistics.planets_captured} captured / "
        f"{statistics.planets_lost} lost (net {net_expansion:+d}). "
        f"Deployment: {score.ships_on_planets:,} stationed / "
        f"{score.ships_in_transit:,} in transit. "
        f"Production: +{score.production:,}/round; "
        f"average kill rate: {score.average_kill_pct:.1f}%."
    )


def game_report(game: GalacticConquest) -> str:
    standings = game.scores()
    if not standings:
        return "Game over: no players to report."

    winner_score = standings[0]
    winner = game.player(winner_score.player_id)
    winner_statistics = game.battle_statistics[winner.id]
    lines = [
        "GALACTIC CONQUEST — FINAL RESULTS",
        "",
        f"WINNER: {winner.name}",
        f"Final score: {winner_score.value:,}",
        f"Empire: {winner_score.planets} planets, "
        f"{winner_score.ships_on_planets:,} ships stationed, "
        f"{winner_score.ships_in_transit:,} ships in transit.",
        "Strategy snapshot: " + strategy_summary(winner_score, winner_statistics),
        f"Battle record: {winner_statistics.battles_won} wins / "
        f"{winner_statistics.battles_lost} losses; "
        f"{winner_statistics.ships_lost:,} ships lost.",
        "",
        "FINAL STANDINGS",
    ]

    for rank, score in enumerate(standings, start=1):
        player = game.player(score.player_id)
        statistics = game.battle_statistics[player.id]
        label = "Winner" if rank == 1 else "Runner-up" if rank == 2 else f"Place {rank}"
        lines.extend(
            (
                f"{rank}. {label}: {player.name} — score {score.value:,}",
                f"   Planets: {score.planets} | ships: {score.ships_on_planets:,} "
                f"stationed, {score.ships_in_transit:,} in transit",
                f"   Production: +{score.production:,}/round | "
                f"average kill rate: {score.average_kill_pct:.1f}%",
                f"   Battles: {statistics.battles_won} wins / "
                f"{statistics.battles_lost} losses | ships lost: "
                f"{statistics.ships_lost:,} | planets captured/lost: "
                f"{statistics.planets_captured}/{statistics.planets_lost}",
            )
        )
    discovered_labels = set().union(*game.discovered_planets.values())
    lines.extend(
        (
            "",
            "DISCOVERED PLANET STATUS",
            "Planet  Current owner        Ships  Production  Kill",
            "------  --------------------  -----  ----------  ----",
        )
    )
    for label in sorted(discovered_labels):
        planet = game.planet(label)
        owner_name = (
            "Neutral"
            if planet.owner is None
            else game.player(planet.owner).name
        )
        lines.append(
            f"{planet.label:<6}  {owner_name:<20.20}  "
            f"{planet.ships:>5,}  {planet.production:>10,}  {planet.kill_pct:>3}%"
        )
    return "\n".join(lines)
