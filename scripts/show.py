#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11,<3.15"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Selectively read DSDD model sections, catalog items, and task deltas."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dsdd.show import main

if __name__ == "__main__":
    sys.exit(main())
