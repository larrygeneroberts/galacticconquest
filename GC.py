#!/usr/bin/env python3
"""Launch the Galactic Conquest desktop game from the project directory."""

from pathlib import Path
import sys


def main() -> int:
    source_directory = Path(__file__).resolve().parent / "src"
    sys.path.insert(0, str(source_directory))
    from galactic_conquest.GalacticConquestGui import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
