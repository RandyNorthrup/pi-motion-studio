#!/usr/bin/env python3
"""Write the layouts for TouchOSC to docs/touchosc, for everybody who wants them without a running studio.

They are the same files that the controls offer. A test compares them with what
the program makes, so run this after every change of the layout or of the
parameters.

Usage: python scripts/build_touchosc.py
"""

from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from motion_studio import config  # noqa: E402
from motion_studio.lightshow.sync.hub import Sync  # noqa: E402
from motion_studio.lightshow.touchosc import layout  # noqa: E402
from motion_studio.studio import Studio  # noqa: E402

OUT = ROOT / "docs" / "touchosc"


def main():
    with tempfile.TemporaryDirectory() as folder:
        config.CONFIG_FILE = Path(folder) / "studio.json"   # the settings of whoever runs this stay as they are
        studio = Studio()
        studio.sync = Sync(studio, network=False)
        OUT.mkdir(parents=True, exist_ok=True)
        for size in "tablet", "phone":
            file = OUT / f"Motion-Studio-{size}.tosc"
            file.write_bytes(layout(studio.parameters, phone=size == "phone"))
            print(f"{file.relative_to(ROOT)}: {file.stat().st_size} bytes")
        studio.sync.close()


if __name__ == "__main__":
    main()
