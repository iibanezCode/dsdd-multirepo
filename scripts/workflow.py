#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Internal workflow operations for the DSDD skills."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dsdd.cli import main
from dsdd.show import main as show

if __name__ == "__main__":
    args = sys.argv[1:]
    sys.exit(show(args[1:]) if args[:1] == ["--show"] else main(args))
