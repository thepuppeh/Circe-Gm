# SPDX-License-Identifier: AGPL-3.0-only
"""Build a Smoke-test archive from the same manifest the updater installs."""
import argparse
from hashlib import sha256
from pathlib import Path

from update_manifest import create_archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    args.archive.parent.mkdir(parents=True, exist_ok=True)
    create_archive(args.source.resolve(), args.archive)
    print(f"{sha256(args.archive.read_bytes()).hexdigest()}  {args.archive.name}")


if __name__ == "__main__":
    main()
