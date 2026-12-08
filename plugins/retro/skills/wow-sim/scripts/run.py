#!/usr/bin/env python3
"""Entry point for `itt run wow-sim ...`; see wowsim.py for commands."""
import runpy
from pathlib import Path

if __name__ == "__main__":   # worker processes re-import this file; only the parent runs the CLI
    runpy.run_path(str(Path(__file__).with_name("wowsim.py")), run_name="__main__")
