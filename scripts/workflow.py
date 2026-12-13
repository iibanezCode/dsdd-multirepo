#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11,<3.15"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Internal workflow operations for the DSDD skills."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dsdd.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
