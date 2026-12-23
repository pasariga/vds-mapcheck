# Inspect a temporary multi-file HBT+ catalogue

[pynbody 2.8.0](https://github.com/pynbody/pynbody/blob/9566f01ab2feb514a16bd93d127faf87e6ea4831/pynbody/halo/hbtplus.py) reads multi-file halo catalogues through a temporary virtual HDF5 file. The master can live in the system temporary directory while absolute source filenames point to a separate data volume. With the usual read-only dataset volume, writing a temporary master alongside the shards may not be an option.

Keep the catalogue open. For a known master, use:

```sh
vds-mapcheck "$master" Subhalos --source-root "$catalogue/034" --at 477 --json
```

In Python, for the pinned reader:

```python
from pathlib import Path
import pynbody
from pynbody.halo.hbtplus import HBTPlusCatalogue
from vds_mapcheck import inspect

catalogue = Path("gadget4_subfind_HBT_multifile").resolve()
snapshot = pynbody.load(catalogue / "snapshot_034.hdf5")
halos = HBTPlusCatalogue(snapshot)
master = halos._file.filename  # Version-specific observation hook, not public API.
result = inspect(master, "Subhalos", (477,), source_root=catalogue / "034")
assert result["status"] == "ok"
print(result["mappings"][0])
```

The [public pynbody test data](https://pynbody.pontzen.uk/testdata/gadget4_subfind_HBT.tar.gz) used here has SHA-256 `62b13f58cf500c12cb37f070f8ef74bc37fd12a5449f27331836438b0ab3b0c5`. Extract it into a fresh directory, retaining the single-file snapshot referenced by the multi-file example's symlink. No catalogue data is distributed here. These are cosmological simulation test data, not an observational survey.

The native catalogue has 2,349 halo records in four shards (16, 13, 448, 1,872). Checking Subhalos, SubhaloParticles, NestedSubhalos, and SnapshotId covers 4, 4, 4, and 1 declared mappings respectively. Virtual row 477 maps to row 0 of SubSnap_034.3.hdf5. We compared native and direct-source TrackId at the first and last row of each shard. Geometry alone does not validate particle membership or scientific correctness.

Without an explicit source root the ordinary checker returns unknown for sources outside the master directory. If the source directory is writable, setting TMPDIR to the shard directory **before launching Python** is an alternative that worked with 0.1.0, without any new option. Neither approach discovers orphaned data, remaps missing absolute files, or requires changes to pynbody. This is an independent compatibility test, not an upstream integration or endorsement.

The explicit-root run also passed on a separate copy with the four shard files set to mode 0444 and their directory to 0555, using a non-root account unable to write there. The ordinary system temporary directory stayed writable. The flag only expands which existing absolute source paths can be inspected; it is not an HDF5 prefix override, a security sandbox, or general support for external links.
