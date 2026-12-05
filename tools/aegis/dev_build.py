"""Compatibility entry point for the Aegis source-to-package build."""
from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from build_aegis_package import BASE, main, release_version


if __name__ == "__main__":
    raise SystemExit(main())
