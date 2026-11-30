"""Read-only camera discovery diagnostic. Run with camera_viewer Python."""
from pathlib import Path
import sys
import os
import traceback
from harvesters.core import Harvester

PRODUCERS = [
    Path(r"C:\Workdir\Programs\CVB\GenICam\bin\win64_x64\TLIs\GEVTL.cti"),
    Path(r"C:\Program Files\JAI\SDK\bin\JaiGevTL.cti"),
]

def main():
    print("Python:", sys.executable, flush=True)
    for path in PRODUCERS:
        print(f"\n--- {path} ---", flush=True)
        if not path.is_file():
            print("Producer not found.")
            continue
        h = Harvester()
        dll_dir = os.add_dll_directory(str(path.parent))
        try:
            h.add_file(str(path))
            h.update()
            print(f"Devices found: {len(h.device_info_list)}")
            for device in h.device_info_list:
                print(device)
        except Exception:
            traceback.print_exc()
        finally:
            try:
                h.reset()
            finally:
                dll_dir.close()

if __name__ == "__main__":
    main()
