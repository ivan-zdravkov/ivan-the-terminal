#!/usr/bin/env python3
"""Entry point for `itt run ps2-opl ...`; see ps2opl.py for commands."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("ps2opl.py")), run_name="__main__")
