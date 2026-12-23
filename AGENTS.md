# AI Client Mascot Icons

Public raster icon collection. The source artwork in `sources/` is the basis of the generated `png/`, `icns/`, and `ico/` assets. `catalog.json` maps clients to source images, including the shared WorkBuddy design.

- Copyright (c) 2026 Miyalizi. License: MITNC-1.0; preserve the canonical LICENSE body.
- Run `python3 -m pip install -r requirements.txt` and `python3 scripts/build_icons.py` to regenerate icons.
- Before publishing changes, verify transparent 1024×1024 PNGs, valid multi-resolution ICNS files, and valid multi-resolution ICO files (16/24/32/48/64/128/256), plus `python3 scripts/check_mitnc.py --repo . --expected-holder Miyalizi`.
- Keep this repository limited to distributable artwork and build files.
