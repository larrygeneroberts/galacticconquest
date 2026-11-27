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
a save file. You can also load a save directly with `python GC.py --load PATH`.

In the GUI, choose **File → New game → Single player vs computer** and select
Low, Medium, or High difficulty for a computer opponent.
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

The terminal edition can be launched without the GUI extra:

```bash
python -m galactic_conquest.GalacticConquest
```

For a CLI-only setup, install just the test tools with
`python -m pip install -e ".[dev]"`; GUI-specific tests will be skipped when
PySide6 is not installed. `GC.py` adds the local `src/` directory itself, so
no `PYTHONPATH` setting is required when launching it from the project root.

## Planet discovery

Planet locations are visible from the start, but owner, ship count, production,
and kill rate are hidden until each player captures a planet. Discovery is
personal and persists if a planet is later lost. Saves preserve each player's
discovered planets. In single-player games, the map uses the computer's color
for its occupied planets so its territory is visible; undiscovered planet
details such as ship counts and production remain hidden.

## Project layout

- `src/galactic_conquest/` — game package
- `tests/` — automated tests
- `.github/workflows/tests.yml` — runs tests on pushes and pull requests

## Development

Add game code under `src/galactic_conquest/` and matching tests under `tests/`.
The GitHub Actions workflow runs the test suite on Python 3.11, 3.12, and 3.13.

## Publish to GitHub

Create an empty public repository named `galactic-conquest` at
`https://github.com/new`. Do not initialize it with a README, `.gitignore`, or
license; those files are already present here. Then run from this directory:

```bash
git add .
git commit -m "Initial Galactic Conquest project scaffold"
git remote add origin https://github.com/larrygeneroberts/galactic-conquest.git
git push -u origin main
```
