from pathlib import Path
import argparse
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import portakit as core


def main():
    parser = argparse.ArgumentParser(description="Read published managed layout names.")
    names = {"root": core.DEFAULT_ROOT, "catalog": core.CATALOG_NAME,
             "state": core.STATE_NAME, "evidence": core.EVIDENCE_DIR}
    parser.add_argument("names", nargs="+", choices=names)
    for name in parser.parse_args().names:
        print(names[name])


if __name__ == "__main__":
    main()
