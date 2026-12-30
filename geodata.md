# GeographicLib data for MAVROS

The three external models are EGM96 at five arc minutes (`egm96-5`), EGM96 gravity (`egm96`) and Enhanced Magnetic Model 2015 (`emm2015`). These model names and all seven file hashes are fixed in [the data manifest](scripts/geodata.json).

The software package excludes the models. The download utilities and the datasets have separate licensing considerations. The model files identify the National Geospatial-Intelligence Agency and the National Oceanic and Atmospheric Administration as sources. These labels do not establish redistribution permission. Obtain the models separately under terms that apply to your use. The helper does not contact any server.

## Install local data

Use a local directory containing `egm96-5.tar.bz2`, `egm96.tar.bz2` and `emm2015.tar.bz2`. The manifest lists the upstream locations used by the GeographicLib download tools. Verification covers uncompressed file bytes, sizes and membership. Archive hashes are unavailable.

Choose a new directory below an existing writable parent. The following commands require Linux and Python 3.9 or newer.

```sh
python3 scripts/geodata.py verify --archives "$ARCHIVES"
python3 scripts/geodata.py install --archives "$ARCHIVES" --root "$DATA"
python3 scripts/geodata.py verify --root "$DATA"
```

For an extracted tree containing exactly `geoids/`, `gravity/` and `magnetic/` and the seven listed files, use `--source "$INPUT"` instead of `--archives "$ARCHIVES"` when installing. Existing destinations stay untouched.

After sourcing the ROS setup script, set the following variable in the process that starts MAVROS.

```sh
export GEOGRAPHICLIB_DATA="$DATA"
```

Use an absolute path readable by the runtime user. Local verification checks identity and integrity only. It does not determine model suitability or grant distribution rights.

## Packaging checks

Use `python3 scripts/geodata.py check-package --root "$STAGE"` before packing and `python3 scripts/geodata.py check-package --deb "$DEB"` afterward. The gate rejects a GeographicLib data directory, known model filenames, their archives and renamed copies of locked files. Give it the actual package staging root. Do not copy the external directory into that tree.
