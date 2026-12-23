"""Inspect finite HDF5 virtual mappings without reading dataset values."""

import argparse
import json
import os
from dataclasses import dataclass
from math import gcd, prod
from pathlib import Path, PureWindowsPath

import h5py


class Unknown(Exception):
    """A mapping is outside the supported contract."""


@dataclass(frozen=True)
class Grid:
    # A regular, finite HDF5 hyperslab, in file-order (C-order).
    start: tuple
    stride: tuple
    count: tuple
    block: tuple

    @classmethod
    def dense(cls, shape):
        if shape is None:
            raise Unknown("null dataspace")
        return cls(
            (0,) * len(shape), (1,) * len(shape), (1,) * len(shape), tuple(shape)
        )

    @classmethod
    def read(cls, space, all_shape):
        if space.get_select_type() == h5py.h5s.SEL_ALL:
            return cls.dense(all_shape)
        if (
            space.get_select_type() != h5py.h5s.SEL_HYPERSLABS
            or not space.is_regular_hyperslab()
        ):
            raise Unknown("not a regular hyperslab")
        s, t, c, b = space.get_regular_hyperslab()
        if h5py.h5s.UNLIMITED in (*c, *b):
            raise Unknown("unlimited hyperslab")
        if all(c) and all(b) and tuple(space.get_select_bounds()[0]) != tuple(s):
            raise Unknown("nonzero dataspace offset")
        return cls(s, t, c, b)

    @property
    def dims(self):
        return tuple(c * b for c, b in zip(self.count, self.block))

    @property
    def size(self):
        return prod(self.dims)

    def coordinate(self, n):
        if not 0 <= n < self.size:
            raise IndexError(n)
        out = []
        for s, t, b, d in reversed(
            list(zip(self.start, self.stride, self.block, self.dims))
        ):
            n, k = divmod(n, d)
            out.append(s + k // b * t + k % b)
        return tuple(reversed(out))

    def ordinal(self, point):
        if len(point) != len(self.start):
            return None
        n = 0
        for x, s, t, c, b, d in zip(
            point, self.start, self.stride, self.count, self.block, self.dims
        ):
            if x < s or not d:
                return None
            # HDF5 may canonicalize a single block to stride=1, block > 1.
            g, off = divmod(x - s, t) if c > 1 else (0, x - s)
            if g >= c or off >= b:
                return None
            n = n * d + g * b + off
        return n

    def first_outside(self, shape):
        if shape is None or len(shape) != len(self.start):
            raise Unknown("source rank differs from the mapped selection")
        if self.size == 0:
            return None
        # Earliest C-order selected coordinate outside any axis. No element enumeration.
        best = None
        tail = 1
        for limit, s, t, c, b, d in reversed(
            list(zip(shape, self.start, self.stride, self.count, self.block, self.dims))
        ):
            if limit <= s:
                k = 0
            elif c == 1:
                k = min(b, limit - s)
            else:
                groups, within = divmod(limit - s, t)
                k = min(d, groups * b + min(within, b))
            if k < d and (best is None or k * tail < best):
                best = k * tail
            tail *= d
        return best


def source_path(name, master, source_root=None):
    # Inspect self-contained file bundles. Do not silently choose between possible roots.
    if name == ".":
        return master
    if "%" in name or any(
        os.environ.get(k) for k in ("HDF5_VDS_PREFIX", "HDF5_VDS_SOURCE_PATH")
    ):
        raise Unknown("formatted names and environment prefixes are not supported")
    raw = Path(name)
    if (
        (not raw.is_absolute() and PureWindowsPath(name).drive)
        or ".." in raw.parts
        or "\\" in name
    ):
        raise Unknown("source is not a portable bundle-relative path")
    path = master.parent / raw
    if not path.is_relative_to(master.parent) and not (
        source_root is not None
        and raw.is_absolute()
        and path.is_relative_to(source_root)
    ):
        raise Unknown("source is outside the master directory")
    if path.resolve() != path:
        raise Unknown("source path crosses a symlink")
    if not path.is_file():
        if raw.is_absolute():
            raise Unknown(
                "missing absolute source; HDF5 basename fallback not inferred"
            )
        other = raw.resolve()
        if other != path and other.is_file():
            raise Unknown("source exists only at a CWD fallback path")
        raise FileNotFoundError(name)
    return path


def hard_dataset(f, name):
    obj = f["/"]
    for component in name.split("/"):
        if not component or component == ".":
            continue
        if not isinstance(obj, h5py.Group):
            raise KeyError("non-group path component")
        link = obj.get(component, getlink=True)
        if link is None:
            raise KeyError("dataset path not found")
        if not isinstance(link, h5py.HardLink):
            raise Unknown("soft and external links are not followed")
        obj = obj[component]
    if not isinstance(obj, h5py.Dataset):
        raise KeyError("path does not identify a dataset")
    return obj


def inspect_mapping(m, master, vshape, point=None, source_root=None):
    row = {"source_file": m.file_name, "source_dataset": m.dset_name}
    vg = Grid.read(m.vspace, vshape)
    if vg.first_outside(vshape) is not None:
        raise Unknown("virtual selection exceeds current extent")
    p = None if point is None else vg.ordinal(point)
    if point is not None and p is None:
        return None
    row["virtual_elements"] = vg.size

    def issue(reason, ordinal=None, source=None):
        found = dict(row, status="problem", reason=reason)
        if ordinal is not None:
            found["virtual_coordinate"] = vg.coordinate(ordinal)
        if source is not None:
            found["source_coordinate"] = source
        return found

    try:
        path = source_path(m.file_name, master, source_root)
        if "%" in m.dset_name:
            raise Unknown("formatted dataset name")
        with h5py.File(path, "r") as f:
            source = hard_dataset(f, m.dset_name)
            if source.is_virtual or source.external:
                raise Unknown("source is nested virtual or externally stored")
            shape = source.shape
            sg = Grid.read(m.src_space, shape)
    except (FileNotFoundError, KeyError) as e:
        return issue(str(e), p if p is not None else (0 if vg.size else None))
    row["source_shape"] = shape
    row["source_elements"] = sg.size
    # Source ALL in a persisted DCPL has a scalar sentinel extent. Evaluate it
    # with the real source extent, not get_select_npoints() on the sentinel.
    if sg.size > vg.size:
        raise Unknown(
            "source selection has surplus elements; projection is not inferred"
        )
    if point is not None:
        if p >= sg.size:
            return issue("source selection exhausted", p)
        sc = sg.coordinate(p)
        if len(sc) != len(shape):
            raise Unknown("source rank differs from mapped selection")
        if any(x >= d for x, d in zip(sc, shape)):
            return issue("source coordinate outside current extent", p, sc)
        return dict(row, status="ok", virtual_coordinate=point, source_coordinate=sc)
    bad = sg.first_outside(shape)
    if bad is not None:
        return issue(
            "source coordinate outside current extent", bad, sg.coordinate(bad)
        )
    if sg.size < vg.size:
        return issue("source selection exhausted", sg.size)
    return dict(row, status="ok")


def may_overlap(a, b):
    """False proves separation. True needs a common point or further analysis."""
    for s, t, c, w, v, u, n, z in zip(
        a.start, a.stride, a.count, a.block, b.start, b.stride, b.count, b.block
    ):
        if not c * w * n * z or s + (c - 1) * t + w <= v or v + (n - 1) * u + z <= s:
            return False
        if c > 1 and n > 1:
            g = gcd(t, u)
            # Can (s + i*t) - (v + j*u) lie in [1-w, z-1]?
            if 1 - w + ((s - v - (1 - w)) % g) > z - 1:
                return False
    return True


def overlap_note(grids):
    if len(grids) < 2:
        return None
    rank = len(grids[0][1].start)
    if not rank:
        return "multiple scalar mappings"
    axis = max(range(rank), key=lambda k: len({g.start[k] for _, g in grids}))
    active = []
    pairs = 0
    for i, g in sorted(grids, key=lambda e: e[1].start[axis]):
        lo = g.start[axis]
        active = [entry for entry in active if entry[0] > lo]
        for _, j, h in active:
            pairs += 1
            if pairs > 100000:
                return "overlap analysis exceeds its comparison budget"
            if may_overlap(g, h):
                return f"mappings {j} and {i} overlap or cannot be proved disjoint"
        end = lo + (g.count[axis] - 1) * g.stride[axis] + g.block[axis]
        active.append((end, i, g))
    return None


def inspect(file, dataset, point=None, *, source_root=None):
    master = Path(file).absolute()
    if master != master.resolve():
        raise Unknown("master path is not canonical or crosses a symlink")
    if source_root is not None:
        source_root = Path(source_root).absolute()
        if source_root.resolve() != source_root or not source_root.is_dir():
            raise Unknown("source root must be an existing canonical directory")
    with h5py.File(master, "r") as f:
        ds = hard_dataset(f, dataset)
        if not ds.is_virtual:
            raise ValueError("not a virtual dataset")
        shape = ds.shape
        if point is not None and (
            len(point) != len(shape)
            or any(x < 0 or x >= d for x, d in zip(point, shape))
        ):
            raise ValueError("coordinate outside virtual extent")
        rows = []
        grids = []
        for i, m in enumerate(ds.virtual_sources()):
            try:
                if point is None:
                    grid = Grid.read(m.vspace, shape)
                    if grid.size:
                        grids.append((i, grid))
                row = inspect_mapping(m, master, shape, point, source_root)
            except (OSError, RuntimeError, ValueError, Unknown) as exc:
                row = {
                    "status": "unknown",
                    "reason": str(exc),
                    "source_file": m.file_name,
                    "source_dataset": m.dset_name,
                }
            if row is not None:
                rows.append(dict(mapping=i, **row))
        note = overlap_note(grids) if point is None else None
        if note is not None or (point is not None and len(rows) > 1):
            state = (
                "unknown"  # No implied precedence for overlapping/unknown selections.
            )
        elif any(r["status"] == "problem" for r in rows):
            state = "problem"
        elif any(r["status"] == "unknown" for r in rows):
            state = "unknown"
        elif point is not None and not rows:
            state = "unmapped"
        else:
            state = "ok"
        result = {
            "schema": 1,
            "dataset": dataset,
            "shape": shape,
            "point": point,
            "status": state,
            "mappings": rows,
        }
        if note or (point is not None and len(rows) > 1):
            result["reason"] = (
                note or "multiple possible mappings; precedence not inferred"
            )
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("dataset")
    parser.add_argument("--at", help="trace one comma-separated zero-based coordinate")
    parser.add_argument(
        "--source-root",
        metavar="DIR",
        help="also allow existing absolute source paths under DIR (not a search path)",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        point = tuple(map(int, args.at.split(","))) if args.at is not None else None
        result = inspect(args.file, args.dataset, point, source_root=args.source_root)
    except (OSError, KeyError, RuntimeError, ValueError, Unknown) as e:
        result = {"schema": 1, "status": "unknown", "reason": str(e), "mappings": []}
    if args.json:
        print(json.dumps(result))
    else:
        print(f"{result['status']}: {args.dataset}", result.get("reason", ""))
        for row in result["mappings"]:
            fields = [
                "mapping " + str(row["mapping"]),
                row["source_file"] + ":" + row["source_dataset"],
                row["status"],
            ]
            if "virtual_coordinate" in row:
                fields.append("virtual " + str(tuple(row["virtual_coordinate"])))
            if "source_coordinate" in row:
                fields.append("source " + str(tuple(row["source_coordinate"])))
            if row.get("reason"):
                fields.append(row["reason"])
            print(" | ".join(fields))
    return {"ok": 0, "unmapped": 0, "problem": 1, "unknown": 2}[result["status"]]
