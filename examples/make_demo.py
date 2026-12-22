"""Write a self-contained two-shard VDS. Never overwrite existing demo files."""

from argparse import ArgumentParser
from pathlib import Path

import h5py
import numpy as np


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument("new_directory", type=Path)
    p.add_argument(
        "--short",
        action="store_true",
        help="truncate the second shard's data to 97 elements",
    )
    args = p.parse_args()
    args.new_directory.mkdir(parents=True, exist_ok=False)
    layout = h5py.VirtualLayout((2, 100), dtype="i4")
    for i in range(2):
        filename = f"shard-{i}.h5"
        size = 97 if args.short and i == 1 else 100
        with h5py.File(args.new_directory / filename, "x") as f:
            f["signal"] = np.arange(size, dtype="i4") + 100 * i
        layout[i] = h5py.VirtualSource(filename, "signal", shape=(100,))
    with h5py.File(args.new_directory / "master.h5", "x") as f:
        f.create_virtual_dataset("images", layout, fillvalue=-1)


if __name__ == "__main__":
    main()
