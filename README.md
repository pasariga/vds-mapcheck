# vds-mapcheck

A read-only geometry checker for HDF5 virtual datasets (VDS). Answer two questions without scanning the image, waveform, or other array payload:

* Do the finite selections declared by this virtual dataset fit the **current** backing datasets? If not, show a virtual coordinate with no corresponding source element.
* For a particular virtual coordinate, which local file, dataset, and source coordinate does the mapping select?

**Experimental (0.1).** Use it on trusted, stationary local files. This is a map check, not an integrity certificate, an image validator, or a guarantee that reads will succeed.

## Try it

With Python 3.10+ in a virtual environment, from a checkout:

```sh
python -m pip install .
python examples/make_demo.py demo --short
vds-mapcheck demo/master.h5 /images
vds-mapcheck demo/master.h5 /images --at 1,96
vds-mapcheck demo/master.h5 /images --at 1,97 --json
```

The layout promises two rows of 100 samples; only the second source has 97. The first command that checks the file reports `problem`, naming `shard-1.h5:signal` and virtual coordinate `(1, 97)`. The point `(1, 96)` still maps to source element `(96,)`. Looking only at whether the files and named datasets open misses this distinction.

### Reading the result

| Status | CLI exit | Meaning |
| --- | --- | --- |
| `ok` | 0 | All checked finite mappings fit; or the requested coordinate has one in-extent mapping. |
| `unmapped` | 0 | The requested coordinate is in the virtual extent but no selection covers it. This may be intentional fill. |
| `problem` | 1 | At least one listed mapping lacks its expected source object/selection coverage. The JSON includes a witness coordinate where available. |
| `unknown` | 2 | The geometry or source lookup is unsupported/ambiguous, or the input could not be inspected. Do not treat this as a pass. |

An audit checks **declared mappings**, not whether every cell is mapped. For mixtures, results include per-mapping statuses; a known problem takes precedence over unrelated unknowns. Possible overlap makes the overall verdict unknown rather than assigning source precedence. Coordinates are zero-based in HDF5 file (C) order. The traversal rank may differ between source and virtual dataset. The JSON object has `schema: 1`; use the `status` field, not error-message text, in integrations.

## How it works

HDF5 stores each mapping's virtual selection, source file/dataset name, and source selection. A stored source `ALL` can appear as a scalar sentinel, even when the current source is a large array. The checker resolves it using the source's current shape. For fixed regular hyperslabs, it maps the selected coordinate's ordinal to the other selection, accounting for separate starts, strides, counts and block sizes. It computes the first out-of-extent witness from those descriptors rather than enumerating data values. Overlap checks use a bounded sweep and conservative separation tests. If disjointness cannot be shown, the result is unknown.

### Scope

* Normal local files: by default the source must exist under the master file's directory (including existing absolute paths inside that tree), or be the special same-file name `.`. If a trusted application writes its master elsewhere, pass `--source-root DIR` (Python: `inspect(file, dataset, source_root=DIR)`) to also permit existing absolute sources in that directory tree. This is not a search path: relative mappings are never rebased, and a missing absolute path remains unknown. [Worked example: a temporary pynbody catalogue](examples/PYNBODY.md). Only hard-link dataset paths are followed explicitly. A missing relative source is a problem when no alternative lookup is detected.
* Prefix overrides, missing absolute files with possible basename fallback, CWD-only sources, noncanonical/symlinked paths, formatted names, unlimited or irregular hyperslabs, nonzero selection offsets, nested VDS, external storage and link indirection are not certified. Surplus source elements are unknown, not assumed corrupt.
* The tool reads HDF5 metadata, not element payloads. It does **not** check filters, dtype conversions, chunk contents, source identity/history, or whether concurrent changes are coherent. Normal HDF5 library opening/metadata behavior still applies; this tool is not an isolation boundary for untrusted files. An out-of-extent mapping can yield fill or raise an error, depending on the mapping and library. It does not follow that every point in a flagged mapping fails.
* Tested on Linux with h5py 3.14.0/HDF5 1.14.6 and h5py 3.16.0/HDF5 2.0.0. Windows native path resolution and live SWMR writers are outside the validated scope.

## Why not just use the existing checker?

[European XFEL's hdf5-vds-check](https://github.com/European-XFEL/hdf5-vds-check) checks whether source files and named datasets are accessible. Use it for file-wide discovery and access checks. It does not promise to check source extents. A [reported shape mismatch](https://groups.google.com/g/h5py/c/yDzW-UgpYzY) passed the access check but failed during a real read. The [HDF Group's h5dump examples](https://support.hdfgroup.org/documentation/hdf5/latest/_v_d_s_t_n.html) show how to inspect raw selection descriptors. This tool computes witnesses directly and can trace one cell.

In the [official h5py example](https://github.com/h5py/h5py/blob/3.16.0/examples/vds_simple.py), after shortening just the third source from 100 samples to 97, hdf5-vds-check 1.1 still reported all four source datasets accessible. Here the audit named virtual coordinate `(2, 97)`; a native HDF5 read succeeded at `(2, 96)` and failed at `(2, 97)`.

A second acceptance test used the official **synthetic** 16-module AGIPD fixture and CXI writer from [European XFEL EXtra-data](https://github.com/European-XFEL/EXtra-data/blob/c0b5af1d2711571bb22b4de5ae49b10f142c9cac/extra_data/tests/test_components.py). Its 16 GiB logical float32 image is sparse test data, not a measured beamline run or a performance benchmark. The audit checked 16 mappings; placing a marker at module 4 source `(0,18,99)` was recovered at the predicted virtual position `(0,4,18,99)`. Shrinking module 4 by one frame identified virtual `(4095,4,0,0)`, mapped to source `(4095,0,0)` beyond its extent. In that fixture a native read returned zero instead of raising an exception. See [reproduction](examples/ACCEPTANCE.md).

## Develop

```sh
python -m pip install -e . pytest
python -m pytest -q
```

MIT licensed. Developed and tested with AI assistance; no independent beamline operator trial is claimed.
