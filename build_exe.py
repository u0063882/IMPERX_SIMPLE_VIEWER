"""Build the installed viewer's self-contained Windows application directory."""
import os
import shutil
import subprocess
import sys
from pathlib import Path
import pefile

ROOT = Path(__file__).resolve().parent
BIN = Path(os.environ.get("ARAVIS_BIN", r"C:\msys64\ucrt64\bin"))
STAGE = ROOT / "build" / "aravis_bundle"
SYSTEM = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"

def collect():
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    queue = ["libaravis-0.8-0.dll", "libglib-2.0-0.dll", "libgobject-2.0-0.dll"]
    done = set()
    while queue:
        name = queue.pop()
        key = name.lower()
        if key in done:
            continue
        done.add(key)
        path = BIN / name
        if not path.is_file():
            if (SYSTEM / name).is_file() or key.startswith(("api-ms-win-", "ext-ms-win-")):
                continue
            raise FileNotFoundError(f"Unresolved native dependency: {name}")
        shutil.copy2(path, STAGE / path.name)
        print(f"Bundled: {path.name}", flush=True)
        pe = pefile.PE(str(path), fast_load=True)
        try:
            pe.parse_data_directories(directories=[
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
            for group in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
                for entry in getattr(pe, group, []):
                    queue.append(entry.dll.decode("ascii"))
        finally:
            pe.close()

def main():
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise RuntimeError("Run using 64-bit Windows Python.")
    collect()
    # Bundle the native DLL set together, isolated from Python/Qt DLLs.
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--onedir", "--windowed", "--name", "ImperxViewer",
            "--exclude-module", "PyQt5", "--exclude-module", "PyQt6",
            "--add-data", f"{STAGE};aravis", str(ROOT / "main.py")]
    subprocess.run(args, cwd=ROOT, check=True)
    print("Application built: dist/ImperxViewer/ImperxViewer.exe")

if __name__ == "__main__":
    main()
