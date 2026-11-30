"""Build the installed viewer's self-contained Windows application directory."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import pefile

ROOT = Path(__file__).resolve().parent
BIN = Path(os.environ.get("ARAVIS_BIN", r"C:\msys64\ucrt64\bin"))
OUTPUT = Path(os.environ["LOCALAPPDATA"]) / "ImperxViewerBuild"
SYSTEM = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"

def collect(stage):
    stage.mkdir(parents=True)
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
        shutil.copy2(path, stage / path.name)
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
    OUTPUT.mkdir(parents=True, exist_ok=True)
    # Invalidate the previous build marker before starting.
    marker = OUTPUT / "build_ready.txt"
    marker.unlink(missing_ok=True)
    dist = Path(tempfile.mkdtemp(prefix="dist-", dir=OUTPUT))
    # Use a unique local temporary directory, outside the OneDrive project.
    # A previous locked staging folder no longer prevents a new build.
    with tempfile.TemporaryDirectory(prefix="ImperxViewer-build-", ignore_cleanup_errors=True) as temp:
        work = Path(temp)
        stage = work / "aravis_bundle"
        collect(stage)
        args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                "--onedir", "--windowed", "--name", "ImperxViewer",
                "--exclude-module", "PyQt5", "--exclude-module", "PyQt6",
                "--workpath", str(work / "pyinstaller"),
                "--specpath", str(work),
                "--distpath", str(dist),
                "--add-data", f"{stage};aravis", str(ROOT / "main.py")]
        subprocess.run(args, cwd=work, check=True)
    marker.write_text(str(dist / "ImperxViewer"), encoding="utf-8")
    print(f"Application built: {dist / 'ImperxViewer' / 'ImperxViewer.exe'}")

if __name__ == "__main__":
    main()
