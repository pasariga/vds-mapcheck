# Reproduce the external-fixture checks

Use disposable directories and a local copy of this project. No experiment data or upstream fixture code is included in this repository.

## h5py stack example

1. In a fresh virtual environment, install this checkout and `hdf5-vds-check==1.1`. Download [the original vds_simple.py from h5py 3.16.0](https://github.com/h5py/h5py/blob/3.16.0/examples/vds_simple.py).
2. Run that script **in an empty temporary directory**. It writes `0.h5` through `3.h5` plus `VDS.h5`. Confirm `vds-mapcheck VDS.h5 /vdata` reports four healthy mappings.
3. Only in that disposable fixture, replace `2.h5:data` by a one-dimensional int32 dataset with elements 3 through 99 inclusive (97 in total). Do not change the master.
4. Compare `hdf5-vds-check VDS.h5` and `vds-mapcheck VDS.h5 /vdata`. For a native read comparison, open `h5py.File("VDS.h5", "r")` and request `f["vdata"][2,96]` and `f["vdata"][2,97]` separately. The first reads 99; the second raises an OSError on the tested versions. The candidate enumerates the first unmapped source ordinal, not an error from reading payload.

## European XFEL detector fixture

Install the [EXtra-data checkout](https://github.com/European-XFEL/EXtra-data/tree/c0b5af1d2711571bb22b4de5ae49b10f142c9cac) at commit `c0b5af1d2711571bb22b4de5ae49b10f142c9cac` in the same development environment (separate from ordinary tool dependencies). The following recipe generates **new mock files**; run the source changes only in these disposable files.

```python
from pathlib import Path
from tempfile import mkdtemp

from extra_data import RunDirectory
from extra_data.components import AGIPD1M
from extra_data.tests.make_examples import make_spb_run

root = Path(mkdtemp()).resolve()
run = root / "run"
run.mkdir()
make_spb_run(str(run), raw=False, format_version="1.0")
AGIPD1M(RunDirectory(str(run))).write_virtual_cxi(str(root / "demo.cxi"))
print(root)
```

Audit `demo.cxi /entry_1/instrument_1/detector_1/data` in that directory. It has 16 mappings over shape (4096,16,512,128). Trace `--at 0,4,18,99` to obtain the module-04 filename and full source dataset path (do not assume a fixed mapping index). Set the returned source coordinate to a unique small float; close the source before reopening the master to read the same virtual point. Resize the generated module-04 dataset along axis 0 from 4096 to 4095. Run the audit again: only module 4 is out of extent, with virtual witness (4095,4,0,0). In this fixture the native HDF5 2.0.0 read at that point yielded 0.0, not an error. No claim is made about missing-pixel recovery or detecting wrong-but-in-bounds values.
