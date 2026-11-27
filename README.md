# Galactic Conquest

A Python re-creation of the classic Galactic Conquest game.

## Requirements

- Python 3.11 or newer

## Set up for development

From the project directory, create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the project and its test tools:

```bash
python -m pip install -e ".[dev]"
```

Run the tests:

```bash
python -m pytest
```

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
