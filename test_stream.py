"""Live acquisition smoke test. Close other camera viewers first.
Run in VS Code using the camera_viewer environment.
Press Q or Escape to stop. No persistent camera settings are saved.
"""
import os
from pathlib import Path
import time
import traceback
import faulthandler
import argparse

import cv2
import numpy as np
from harvesters.core import Harvester

CTI = Path(r"C:\Program Files\JAI\SDK\bin\JaiGevTL.cti")
SERIAL = "440433"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=int, default=None, help="Override discovery index")
    args = parser.parse_args()
    faulthandler.enable()
    faulthandler.dump_traceback_later(20, repeat=True)
    dll_dir = os.add_dll_directory(str(CTI.parent))
    h = Harvester()
    ia = None
    started = False
    try:
        h.add_file(str(CTI))
        h.update()
        candidates = [i for i, d in enumerate(h.device_info_list)
                      if str(d.serial_number) == SERIAL]
        if not candidates:
            raise RuntimeError("Imperx camera not found.")
        if args.index is not None:
            if args.index not in candidates:
                raise RuntimeError(f"Index {args.index} not in camera candidates {candidates}")
            candidates = [args.index]
        # Try duplicate transport entries independently.
        for index in candidates:
            try:
                print(f"Opening device index {index}", flush=True)
                ia = h.create(index)
                break
            except Exception:
                traceback.print_exc()
        if ia is None:
            raise RuntimeError("Could not open any Imperx transport entry.")
        nodes = ia.remote_device.node_map
        # Read current camera parameters, including legacy names.
        for name in ("Width", "Height", "PixelFormat", "AcquisitionMode",
                     "TriggerMode", "ExposureTime", "ExposureTimeAbs",
                     "AcquisitionFrameRate", "AcquisitionFrameRateAbs",
                     "ExposureAuto", "Gain", "GainRaw"):
            try:
                node = getattr(nodes, name)
                print(f"{name}: {node.value}", flush=True)
            except Exception:
                pass
        # Existing settings are already continuous and trigger off.
        # Avoid any camera writes before starting acquisition.
        print("Calling ia.start() ...", flush=True)
        ia.start()
        print("ia.start() returned", flush=True)
        started = True
        print("Streaming. Press Q or Escape to quit.", flush=True)
        t0 = time.monotonic()
        count = 0
        cv2.namedWindow("Imperx live test", cv2.WINDOW_NORMAL)
        print("Waiting for first frame ...", flush=True)
        while True:
            buffer = ia.try_fetch(timeout=2.0)
            if buffer is None:
                print("No frame within 2 seconds.", flush=True)
            else:
                with buffer:
                    component = buffer.payload.components[0]
                    data = np.asarray(component.data)
                    w, height = component.width, component.height
                    fmt = str(component.data_format)
                    if count == 0:
                        print(f"First frame: {w} x {height}, {fmt}, {data.dtype}", flush=True)
                    if not fmt.startswith("Mono") or data.size != w * height:
                        raise RuntimeError(f"Unsupported smoke-test format: {fmt}, {data.shape}. Send this output for format support.")
                    image = data.reshape(height, w).copy()
                # Preview conversion only; original data is not changed.
                if image.dtype != np.uint8:
                    bits = next((b for b in (16, 14, 12, 10, 8) if fmt.startswith(f"Mono{b}")), 16)
                    image = np.clip(image.astype(np.float32) * 255 / (2**bits - 1), 0, 255).astype(np.uint8)
                count += 1
                cv2.imshow("Imperx live test", image)
                elapsed = time.monotonic() - t0
                if elapsed >= 2:
                    print(f"Received FPS: {count / elapsed:.2f}", flush=True)
                    t0, count = time.monotonic(), 0
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break
            if cv2.getWindowProperty("Imperx live test", cv2.WND_PROP_VISIBLE) < 1:
                break
    finally:
        try:
            if ia is not None:
                try:
                    if started:
                        ia.stop()
                finally:
                    ia.destroy()
        finally:
            try:
                h.reset()
            finally:
                cv2.destroyAllWindows()
                dll_dir.close()
                faulthandler.cancel_dump_traceback_later()

if __name__ == "__main__":
    main()
