"""Build the Windows x64 Sender and Receiver packages."""

import argparse
from pathlib import Path
import sqlite3
import subprocess
import sys
import sysconfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sysconfig.get_platform() != "win-amd64":
        parser.error("Build with Windows x64 Python.")
    version = sqlite3.sqlite_version_info
    if not (
        version >= (3, 51, 3)
        or (3, 50, 7) <= version < (3, 51, 0)
        or (3, 44, 6) <= version < (3, 45, 0)
    ):
        parser.error(f"SQLite {sqlite3.sqlite_version} needs the WAL-reset fix.")

    print(f"Python {sys.version.split()[0]}, SQLite {sqlite3.sqlite_version}", flush=True)
    source = Path(__file__).resolve().parent
    output = args.output.resolve()
    for role in ("Sender", "Receiver"):
        subprocess.run(
            [
                sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--console",
                "--name", f"ClinicCall-{role}", "--paths", str(source.parent),
                "--distpath", str(output / "dist"), "--workpath", str(output / "work"),
                "--specpath", str(output), str(source / f"{role.lower()}_entry.py"),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
