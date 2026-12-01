# Galactic Conquest

A Python modernization inspired by **Rick Raddatz's original Galactic Conquest
(1987)**, bringing its space-conquest gameplay to desktop, terminal, and browser
players.

## Original game and special thanks

**A huge thank you to Rick Raddatz for creating Galactic Conquest and for
generously allowing us to use his code in this modernization effort.** His
original game is the inspiration behind this project, and we are grateful for
the opportunity to bring that experience to a new generation of players.

Explore the original version:

- [Download the original DOS game (ZIP)](https://www.galcon.com/history/files/gcdos.zip), linked from the [Galcon history page](https://www.galcon.com/history.html).
- [Play the original game in your browser or download it at DOSGames.com](https://dosgames.com/game/galactic-conquest).
- [Read Rick's original game documentation](https://www.gamesdatabase.org/Media/SYSTEM/Microsoft_DOS/Manual/formated/Galactic_Conquest.htm).

See the [release notes](RELEASE_NOTES.md) for modernization highlights and credits.

## Requirements

- Python 3.11 or newer (the CI workflow tests Python 3.11–3.13)
- Git, if cloning the repository
- PySide6 Essentials for the desktop GUI; the `gui` install extra provides it

Install Python 3.11+ from [python.org](https://www.python.org/downloads/) or
your operating system's package manager, and ensure `python3` runs it. No
separate Qt SDK or compiler is required for the GUI wheels.

## Set up for development

On macOS or Linux, from the project directory create and activate a virtual
environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the project, test tools, and GUI dependency:

```bash
python -m pip install -e ".[dev,gui]"
```

Run the tests:

```bash
python -m pytest
```

The GUI tests use Qt's offscreen platform automatically when
`QT_QPA_PLATFORM` is not already set. No environment variable is needed to
launch the desktop GUI; if you manually set `QT_QPA_PLATFORM=offscreen`, unset
it before launching so the window can appear normally.

Launch the desktop GUI:

```bash
unset QT_QPA_PLATFORM
python GC.py
```

`GC.py` launches the desktop GUI directly from the project directory. On launch,
choose **New game** to start a fresh galaxy or **Load existing** to continue from
a save file. Saves preserve the current player within a round, including orders
already issued. Older saves without a player cursor resume at the first player.
You can also load a save directly with `python GC.py --load PATH`.

In the GUI, choose **File → New game**, set the player count, and assign each
seat to a human or a Low, Medium, or High computer opponent. You can combine
human and computer players in the same game, but at least one seat must be
human.
Select a source and destination to see the travel time on the map and in Fleet
Orders. **Game → Watch battles** optionally plays an animated battle scene with
an orbiting ship, planet impacts, return fire, and actual losses and survivors.
The map uses a layered nebula background with subtle twinkling stars, and the
Recent Events panel keeps the latest three entries.
Both interfaces warn when two turns remain, then display a final standings
report with empire and battle statistics. Battle totals are saved with the game
and are tracked whether or not battle playback is enabled. Both interfaces
provide one state-aware commentary line after each round; the GUI scrolls it
across the news ticker. Toggle **Game → Turn messages** in the GUI or pass
`--no-turn-messages` to the terminal to pause commentary. This setting is saved
with the game and is separate from random planet events.
Toggle optional planet events with **Game → Random events** in the GUI or
`--no-events` in the terminal. Events can shift a revolting planet's allegiance
to another player. Event odds and numerical effects are reconstructed game
rules, not values verified from the original executable. Choose **Low**,
**Medium**, or **High** event frequency and enable or disable events during
new-game setup; **Medium** is the normal setting, and the other levels adjust
the chance by no more than three percentage points either way.
Fleets still in transit after the last player turn advance automatically in
non-playable rounds. Owned planets continue producing ships during this phase,
but no new orders or random events occur. The GUI reveals all fleets and their
remaining travel time; final results are shown after every fleet arrives.
The final report also lists the current stats of every planet discovered by at
least one player; planets never discovered remain hidden from the report.

## Mobile web game

The browser version works on Android, iOS, and desktop without a JavaScript
build step. It supports pass-and-play on one device and shared games that
players can join from separate devices. **Separate devices** is selected by default when creating
a game to open its lobby. Each player joins by game name or code, chooses an
available human seat, enters a name (1–20 characters), and presses **Save name
and reserve seat**. Joining does not assign a player automatically. The creator
also chooses a seat and names their player. The game starts automatically as
soon as every human seat is ready; computer seats count as ready immediately. Reserved seats cannot be renamed by
another browser during setup. Names and seat reservations survive refreshes in
the same browser tab. Computer players wait until the game starts. Choose
**Pass and play** to share one screen and start immediately. Game rules run through the same Python
engine as the desktop game.

Install the small web-server extra in the project virtual environment:

```bash
python -m pip install -e ".[web]"
python -m galactic_conquest.web
```

Open <http://127.0.0.1:8000>. Create a game with an optional custom name (up to
60 characters), choose the human and computer seats, then share its 32-character
game code for other devices to join. Everyone who joins sees the game name;
players can join using that name (case insensitive) or the game code.
Custom names must be unique among active games. Unnamed games use their code. Computer
opponents can be Low, Medium, or High difficulty and take their turns
automatically. Human players take turns using the same game; the page refreshes
shared state automatically. After a human player ends a turn, game details are
hidden until the next human player presses **Ready**. The web version includes
map discovery, fleet orders, random-event setup, transit rounds, and final
standings. During playable turns, the map shows only the active player's fleet
paths and ship markers; all fleet paths become visible in the post-turn transit
phase.
The bottom bulletin shows only general, public commentary; planet changes,
fleet outcomes, and player-specific intel stay out of the ticker.

The command-line server saves games in `.gc-data/games.sqlite3`, with a cap of
100 rooms and expiration after 30 days without activity. Games, reservations,
turn progress, messages, reports, and replays survive server restarts. Use
`--data-file /absolute/path/games.sqlite3` or `GC_DATA_FILE` to choose a stable
location and back up that file. Run one server process; its Waitress threads
share the same room state. Multiple independent worker processes are not
supported by this experimental snapshot store. Existing games in an older
server's memory are not migrated automatically.

After reserving a seat, use **Copy my private rejoin link** to resume as that
player on another device. The link contains the player's seat credential in
its URL fragment and grants control of that seat. Keep it private. Ordinary
game names and codes still open the lobby without assigning a player.

Use **Campaign tools → Change my player name** to rename your reserved player
in the lobby or during a campaign. Names must be unique in that game and use
1–20 characters. Your seat and private rejoin link remain valid; past chat
messages retain the name used when they were sent. **Campaign tools → Join
another game** accepts either a game code or custom game name, as does the
join form on the main menu.

### Access control and room limits

Pass-and-play rooms require the creator's private host credential to view
player intelligence or control turns. A game name or code alone allows public
spectating. The creator's browser saves the credential; **Copy my private
rejoin link** also restores it on another device. Separate-device games
continue to require each player's reserved-seat credential.

By default, each client IP can attempt five room creations per minute and own
at most ten saved rooms, including finished games. The server-wide cap remains
100 rooms. Exceeding a client limit returns HTTP 429; creation-rate responses
include `Retry-After`. The saved-room quota survives restarts and includes
rematches. Creators can use **Delete this game** to free a slot; deletion
permanently removes that room's progress, messages, and replay.

Operators can set `GC_CREATION_RATE_LIMIT` (1–1000 attempts/minute) and
`GC_MAX_ROOMS_PER_CLIENT` (1–100 rooms). Limits use the direct network peer,
not untrusted `X-Forwarded-For` headers. Clients behind the same NAT or reverse
proxy share a quota, so account for that when choosing deployment limits.

For administrative cleanup, optionally set `GC_WEB_ADMIN_CODE` to a separate
random ASCII value of at least 16 characters. A `DELETE` request to
`/api/admin/games/GAME_CODE` requires it in `X-Admin-Code`, plus the normal
`X-Access-Code` if server access protection is enabled. Administrative cleanup
is disabled when no administrator code is configured. Access and administrator
codes must use ASCII characters and be at most 256 characters long.

Malformed authentication headers are rejected before credential conversion.
Imported saves containing opposing zero-damage fleets and defenders are
rejected; round resolution also checks for these stalemates before changing
state. A zero-rated fleet can still reinforce allies or capture an empty
neutral planet.

### Experimental player engagement features

These features are being developed on `experimental/player-engagement`.

- **Pacing and notifications:** Experimental game options offer 1-, 5-, or
  15-minute turns or 24-hour turns. Choose a reminder-only deadline, skip the
  absent player, or let a Medium computer act for that turn. Deadlines are
  evaluated on the next room request; an unattended server does not run a
  separate scheduler. Turn notifications are opt-in, can be disabled, and
  require an open browser tab and browser notification support. They are not
  background push notifications when the browser is closed.
- **Private feedback:** My round reports show captures, losses, arriving
  fleets, production changes, and battle forces and survivors. The latest 30 round reports are kept per player. Only involved
  players see their battle reports; the general bulletin remains public.
- **Upgrades:** During your turn, spend 20 ships stationed on one of your
  planets for +1 production (cap 12) or +5 combat rating (cap 85%). The latter
  affects the garrison and ships launched afterward. Upgrades trade immediate
  fleet strength for longer-term growth or combat effectiveness.
- **Teams and diplomacy:** Enter one team number per seat, such as `1,1,2,2`.
  Teammates share discovered intelligence and fleet routes, and arriving
  friendly fleets reinforce rather than attack. Human opponents in games
  with at least three remaining team groups can propose and mutually accept
  a permanent alliance. At least one opposing team must remain. Everyone,
  team-only, and direct messages are available; joining a team does not reveal
  its older private messages.
- **Galaxy variety:** Balanced starts spread home planets apart and give
  neutral planets equal ship counts, production, and combat ratings. This
  reduces starting variation without promising perfectly symmetrical maps.
  Victory options include the existing score/last-surviving-team rules,
  majority ownership, or claiming every planet. All games retain a turn
  limit and resolve remaining fleets before scoring when that limit is reached.
- **Replays and rematches:** Finished campaigns reveal an ownership timeline
  with a round slider and shareable replay link. Rematch preserves player
  names, reserved seats, computer levels, and game options in a fresh galaxy.
  Each participant can use the rematch button in the original game's final
  view to enter the same new room. Challenge rematches retain the weekly seed.
- **Challenges and records:** The weekly challenge uses a UTC ISO week seed,
  balanced 20-planet galaxy, one human versus a High computer, 20 turns, and no
  random events. Attempts are unlimited; the server lists each player name's
  best completed score for the current week. This is a friendly name-based
  leaderboard. Achievements recognize first conquest, five battle wins, a
  five-world empire, and campaign victory. The browser remembers the best
  finished score under each player name; clearing browser storage clears that
  personal record.

The access-code-protected `/api/metrics` endpoint reports room counts,
started/completed campaigns, rematches, and average elapsed human turn time
for rooms retained by the server.

### Oracle Cloud test deployment

Use an Ubuntu VM with Python 3.11 or newer and Git. Clone the repository,
install the web extra, and run the app on the loopback interface:

```bash
git clone --branch experimental/player-engagement https://github.com/larrygeneroberts/galacticconquest.git galactic-conquest
cd galactic-conquest
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[web]"
export GC_WEB_ACCESS_CODE='replace-with-a-private-random-value-at-least-16-chars'
python -m galactic_conquest.web --host 127.0.0.1 --port 8000
```

For phone access over the internet, put the app behind an HTTPS reverse proxy
such as Caddy and set its upstream to `127.0.0.1:8000`. Configure DNS for the
VM and allow inbound TCP ports 80 and 443 in the OCI network security list and
the VM firewall. A minimal Caddy site is:

```text
game.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Each device enters the server access code once per browser tab, then joins with
the game code. Do not commit the access code or expose the app over plain HTTP
on a public network. Direct remote binding is disabled unless
`GC_WEB_ACCESS_CODE` is set to a value of at least 16 characters; HTTPS is
still required for public use. The `experimental/player-engagement` branch must be pushed to
GitHub before it can be cloned onto the Oracle VM.

The terminal edition can be launched without the GUI extra:

```bash
python -m galactic_conquest.terminal
```

The previous `python -m galactic_conquest.GalacticConquest` command remains
available for compatibility.

For a CLI-only setup, install just the test tools with
`python -m pip install -e ".[dev]"`; GUI-specific tests will be skipped when
PySide6 is not installed. `GC.py` adds the local `src/` directory itself, so
no `PYTHONPATH` setting is required when launching it from the project root.

## Planet discovery

Each player starts on a randomly selected, distinct planet with the same starting
ship count, production, and kill rate. Planet locations and ownership colors are
visible from the start and update when planets change hands. Ship count,
production, and kill rate remain hidden until each player captures a planet.
Discovery is personal and persists if a planet is later lost. Saves preserve
each player's discovered planets. Fleet destinations start blank; select a
target on the map or in Fleet Orders before sending ships.

## Project layout

- `src/galactic_conquest/` — game package
  - `engine.py` — game state, rules, and persistence
  - `ai.py`, `reports.py`, `terminal.py` — computer-player strategy, shared reports, and terminal interface
  - `GalacticConquestGui.py` — desktop application window and startup
  - `gui/` — desktop widgets, dialogs, and shared theme
  - `web.py` and `web_static/` — mobile web interface
- `tests/` — automated tests
- `.github/workflows/tests.yml` — runs tests on pushes and pull requests

## Development

Add game code under `src/galactic_conquest/` and matching tests under `tests/`.
Run `python -m pytest` for engine, API, persistence, and GUI tests. With Node.js
installed, run `node tests/client_engagement.test.mjs` for browser-client logic
checks (no JavaScript dependencies are required). These mock DOM checks do not
replace visual acceptance testing on desktop and mobile browsers.
The GitHub Actions workflow runs engine and web tests on Python 3.11, 3.12,
and 3.13, and GUI tests on Python 3.12 and 3.13. Linux/Python 3.11 with Qt 6.12
passes the GUI assertions but crashes in C-extension cleanup at interpreter
shutdown, so that combination is excluded from GUI CI. Use Python 3.12 or
newer for desktop acceptance testing on Linux.

## Publish to GitHub

Create an empty public repository named `galactic-conquest` at
`https://github.com/new`. Do not initialize it with a README, `.gitignore`, or
license; those files are already present here. Then run from this directory:

```bash
git add .
git commit -m "Initial Galactic Conquest project scaffold"
git remote add origin https://github.com/larrygeneroberts/galacticconquest.git
git push -u origin main
```
