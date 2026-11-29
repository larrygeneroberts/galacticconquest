# Galactic Conquest

A Python re-creation of the classic Galactic Conquest game.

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

Games are held in server memory, capped at 100 active games, and removed after
24 hours without activity. Restarting the server clears all games. The game name or code grants control of that game, so share it only with its players.

### Oracle Cloud test deployment

Use an Ubuntu VM with Python 3.11 or newer and Git. Clone the repository,
install the web extra, and run the app on the loopback interface:

```bash
git clone --branch mobile-support https://github.com/larrygeneroberts/galacticconquest.git galactic-conquest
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
still required for public use. The `mobile-support` branch must be pushed to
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
