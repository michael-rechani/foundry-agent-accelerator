"""Optimize PNGs in place without changing their pixels."""

import argparse
from pathlib import Path

import oxipng


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="+", type=Path)
    for path in parser.parse_args().images:
        original = path.read_bytes()
        optimized = oxipng.optimize_from_memory(original, level=4)
        if len(optimized) < len(original):
            path.write_bytes(optimized)
        print(f"{path.name}: {len(original):,} -> {min(len(original), len(optimized)):,} bytes")


if __name__ == "__main__":
    main()
