"""Module execution entrypoint for `python -m furrbyte_build`."""

from __future__ import annotations

import sys

from furrbyte_build.cli import main

if __name__ == "__main__":
    sys.exit(main())
