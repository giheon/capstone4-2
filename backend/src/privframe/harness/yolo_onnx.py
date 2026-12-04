"""Turn an Ultralytics YOLO checkpoint (.pt) into the ONNX file the `onnx` adapter runs (core/perception/models.py).

The project does not depend on Ultralytics: it pulls in the non-headless OpenCV build, which clashes with ours,
and its licence is AGPL-3.0. So this script runs in an environment of its own and is not part of the package's
commands:

    uv run --no-project --python 3.12 --with ultralytics --with onnx \
        python backend/src/privframe/harness/yolo_onnx.py models/yolo11x_plate-detect.pt [1008]

It writes `<name>.onnx` next to the checkpoint, with a free input size (any multiple of 32), and prints the class
names. Loading a .pt file runs code stored in it (pickle): use this only on checkpoints from people you trust.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("YOLO_OFFLINE", "true")  # no update checks, no downloads


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    from ultralytics import YOLO, settings

    settings.update({"sync": False})  # no usage reports
    source = Path(argv[0]).resolve()
    size = int(argv[1]) if len(argv) > 1 else 1008
    model = YOLO(str(source))
    print("classes:", model.names)
    written = model.export(format="onnx", imgsz=size, dynamic=True, simplify=False, opset=17)
    print("written:", written)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
