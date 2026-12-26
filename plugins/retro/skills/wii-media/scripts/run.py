#!/usr/bin/env python3
"""Entry point for `itt run wii-media ...`; see wiimedia.py for commands."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("wiimedia.py")), run_name="__main__")
