import itertools
import json
import random
import subprocess
import sys

import h5py as h
import numpy as np
import pytest

from vds_mapcheck import Grid, Unknown, inspect, may_overlap


def create(
    tmp,
    shape=(8,),
    srcshape=None,
    source_key="d",
    source_name="s.h5",
    selection=None,
    mapped=None,
    vshape=None,
):
    if srcshape is None:
        srcshape = shape
    if vshape is None:
        vshape = shape
    with h.File(tmp / "s.h5", "w") as f:
        f["d"] = np.arange(np.prod(shape), dtype="i4").reshape(shape)
    layout = h.VirtualLayout(vshape, dtype="i4")
    source = h.VirtualSource(source_name, source_key, srcshape)
    layout[mapped if mapped is not None else ...] = (
        source if selection is None else source[selection]
    )
    with h.File(tmp / "m.h5", "w") as f:
        f.create_virtual_dataset("v", layout, fillvalue=-111)
    return tmp / "m.h5"


def cli(path, *args):
    p = subprocess.run(
        [sys.executable, "-m", "vds_mapcheck", str(path), "v", "--json", *args],
        check=False,
        capture_output=True,
        text=True,
    )
    return p.returncode, json.loads(p.stdout)


def test_small_real_cli(tmp_path):
    m = create(tmp_path, shape=(2, 4), vshape=(8,))
    code, row = cli(m, "--at", "6")
    assert (code, row["mappings"][0]["source_coordinate"]) == (0, [1, 2])
    with h.File(m) as f:
        assert f["v"][6] == 6


def test_short_all_and_early_subset(tmp_path):
    m = create(tmp_path, shape=(2, 3), srcshape=(2, 4), vshape=(8,))
    status, row = cli(m)
    assert status == 1 and row["mappings"][0]["virtual_coordinate"] == [6]
    assert cli(m, "--at", "5")[0] == 0
    assert cli(m, "--at", "6")[0] == 1
    with h.File(m) as f:
        assert f["v"][5] == 5
        with pytest.raises(OSError):
            _ = f["v"][6]


def test_strided_rank_change(tmp_path):
    m = create(
        tmp_path,
        shape=(10,),
        srcshape=(12,),
        vshape=(4, 2),
        selection=h.MultiBlockSlice(start=1, stride=3, count=4, block=2),
    )
    assert inspect(m, "v")["mappings"][0]["virtual_coordinate"] == (3, 0)
    for ix in itertools.product(range(4), range(2)):
        row = inspect(m, "v", ix)["mappings"][0]
        expected = 1 + ix[0] * 3 + ix[1]
        assert row["source_coordinate"] == (expected,)
        with h.File(m) as f:
            if expected < 10:
                assert row["status"] == "ok" and int(f["v"][ix]) == expected
            else:
                assert row["status"] == "problem"


def test_unmapped_gaps(tmp_path):
    m = create(tmp_path, shape=(4,), vshape=(8,), mapped=slice(None, None, 2))
    assert inspect(m, "v", (3,))["status"] == "unmapped"
    with h.File(m) as f:
        assert int(f["v"][3]) == -111
    assert inspect(m, "v", (4,))["mappings"][0]["source_coordinate"] == (2,)


def test_missing_source_distinct_from_corrupted_read(tmp_path):
    m = create(tmp_path)
    (tmp_path / "s.h5").unlink()
    assert inspect(m, "v")["status"] == "problem"
    with h.File(m) as f:
        assert int(f["v"][5]) == -111


def test_source_missing_object(tmp_path):
    assert cli(create(tmp_path, source_key="not_d"))[0] == 1


def test_surplus_not_error(tmp_path):
    m = create(tmp_path, shape=(9,), srcshape=(8,), vshape=(8,))
    assert cli(m)[0] == 2
    with h.File(m) as f:
        assert int(f["v"][7]) == 7


def test_vds_prefix(tmp_path, monkeypatch):
    m = create(tmp_path)
    monkeypatch.setenv("HDF5_VDS_PREFIX", str(tmp_path))
    assert inspect(m, "v")["status"] == "unknown"


def test_external_storage_and_softlink(tmp_path):
    m = create(tmp_path)
    with h.File(tmp_path / "s.h5", "r+") as f:
        del f["d"]
        f.create_dataset("d", (8,), dtype="i4", external=[("extra.raw", 0, 32)])
    assert inspect(m, "v")["status"] == "unknown"
    with h.File(tmp_path / "s.h5", "r+") as f:
        del f["d"]
        f["d"] = h.SoftLink("/else")
    assert inspect(m, "v")["status"] == "unknown"


def test_source_is_external_link(tmp_path):
    m = create(tmp_path, source_key="/entry/d")
    with h.File(tmp_path / "s.h5", "r+") as f:
        f["entry"] = h.ExternalLink("else.h5", "/")
    assert inspect(m, "v")["status"] == "unknown"


def test_nested_virtual_source(tmp_path):
    m = create(tmp_path)
    with h.File(tmp_path / "s.h5", "r+") as f:
        del f["d"]
        f["actual"] = list(range(8))
        v = h.VirtualLayout((8,), "i4")
        v[:] = h.VirtualSource(".", "actual", (8,))
        f.create_virtual_dataset("d", v)
    assert inspect(m, "v")["status"] == "unknown"


def test_self_reference_to_ordinary_dataset(tmp_path):
    m = create(tmp_path, source_name=".", source_key="/ordinary")
    with h.File(m, "r+") as f:
        f["ordinary"] = list(range(8))
    assert inspect(m, "v")["status"] == "ok"


def test_overlap_and_interleaved(tmp_path):
    with h.File(tmp_path / "s.h5", "w") as f:
        f["d"] = list(range(4))
    for gap, expect in [(0, "unknown"), (1, "ok")]:
        l = h.VirtualLayout((8,), "i4")
        s = h.VirtualSource("s.h5", "d", (4,))
        l[::2] = s
        l[gap::2] = s
        with h.File(tmp_path / "m.h5", "w") as f:
            f.create_virtual_dataset("v", l)
        r = inspect(tmp_path / "m.h5", "v")
        assert r["status"] == expect
        assert inspect(tmp_path / "m.h5", "v", (2,))["status"] == expect


def test_unsupported_unlimited(tmp_path):
    u = h.h5s.UNLIMITED
    with h.File(tmp_path / "s.h5", "w") as f:
        f["d"] = list(range(8))
    layout = h.VirtualLayout((8,), dtype="i4", maxshape=(None,))
    s = h.VirtualSource("s.h5", "d", (8,), maxshape=(None,))
    layout[:u] = s[:u]
    with h.File(tmp_path / "m.h5", "w") as f:
        f.create_virtual_dataset("v", layout)
    assert cli(tmp_path / "m.h5")[0] == 2


def test_irregular_and_offset_grid():
    space = h.h5s.create_simple((14,))
    space.select_hyperslab((1,), (1,))
    space.select_hyperslab((3,), (3,), op=h.h5s.SELECT_OR)
    with pytest.raises(Unknown):
        Grid.read(space, (14,))
    space.select_hyperslab((1,), (2,), stride=(3,))
    space.offset_simple((2,))
    with pytest.raises(Unknown):
        Grid.read(space, (14,))


@pytest.mark.parametrize("path", ["../outside.h5", "shard%0b.h5", "x%y"])
def test_unsupported_sources(tmp_path, path):
    # Literal % in the HDF5 stored name uses %%.
    name = path.replace("%", "%%")
    assert inspect(create(tmp_path, source_name=name), "v")["status"] == "unknown"


def test_bad_cli_inputs(tmp_path):
    m = create(tmp_path)
    for coords in ["-1", "8", "1,2", "x"]:
        assert cli(m, "--at", coords)[0] == 2
    assert cli(tmp_path / "absent")[0] == 2


def test_no_payload_reads(tmp_path, monkeypatch):
    m = create(tmp_path)

    def fail(*args):
        raise AssertionError("read array values")

    monkeypatch.setattr(h.Dataset, "__getitem__", fail)
    assert inspect(m, "v")["status"] == "ok"
    assert inspect(m, "v", (5,))["status"] == "ok"


def test_finite_grids_against_enumeration():
    rng = random.Random(713)

    def grid():
        axes = []
        for _ in range(2):
            s = rng.randrange(5)
            c = rng.randrange(1, 4)
            b = rng.randrange(1, 4)
            t = rng.randrange(b, b + 4) if c > 1 else 1
            axes.append((s, t, c, b))
        return Grid(*map(tuple, zip(*axes)))

    def elements(g):
        return list(
            itertools.product(
                *[
                    [s + i * t + j for i in range(c) for j in range(b)]
                    for s, t, c, b in zip(g.start, g.stride, g.count, g.block)
                ]
            )
        )

    for _ in range(500):
        g, other = grid(), grid()
        points = elements(g)
        assert g.size == len(points)
        for n, p in enumerate(points):
            assert g.coordinate(n) == p and g.ordinal(p) == n
        limits = (rng.randrange(15), rng.randrange(15))
        expected = next(
            (n for n, p in enumerate(points) if any(x >= d for x, d in zip(p, limits))),
            None,
        )
        assert g.first_outside(limits) == expected
        if not may_overlap(g, other):
            assert not (set(points) & set(elements(other)))


def test_separate_absolute_source_root(tmp_path):
    data = tmp_path / "data"
    other = tmp_path / "stage"
    data.mkdir()
    other.mkdir()
    master = create(data, source_name=str(data / "s.h5")).rename(other / "m.h5")
    assert cli(master)[0] == 2
    flags = ("--source-root", str(data))
    assert cli(master, *flags)[0] == 0
    assert cli(master, *flags, "--at", "7")[1]["mappings"][0]["source_coordinate"] == [
        7
    ]
    with h.File(master) as f:
        assert f["v"][7] == 7
    with h.File(data / "s.h5", "a") as f:
        del f["d"]
        f["d"] = np.arange(7)
    code, info = cli(master, *flags)
    assert code == 1 and info["mappings"][0]["virtual_coordinate"] == [7]
    assert cli(master, "--source-root", str(other))[0] == 2
    assert cli(master, "--source-root", str(data / "s.h5"))[0] == 2
    alias = tmp_path / "alias"
    alias.symlink_to(data, target_is_directory=True)
    assert cli(master, "--source-root", str(alias))[0] == 2
    (data / "s.h5").rename(other / "s.h5")
    assert (
        cli(master, *flags)[0] == 2
    )  # missing absolute file, basename fallback uncertain


def test_source_root_does_not_rebase_relative_names(tmp_path):
    data = tmp_path / "data"
    stage = tmp_path / "stage"
    data.mkdir()
    stage.mkdir()
    master = create(data).rename(stage / "m.h5")
    assert cli(master, "--source-root", str(data))[0] == 1
