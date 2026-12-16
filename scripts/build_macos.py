"""Build a macOS arm64 OpenTool package with the current Python environment."""

import json
import os
import platform
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("This build requires macOS arm64.")
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    name, version = project["name"], project["version"]
    output = root / f"local-{name}-{version}-macos-arm64.ots"
    with tempfile.TemporaryDirectory(prefix="browser-use-build-") as directory:
        build = Path(directory)
        entry = build / "entry.py"
        entry.write_text("from opentool_server_browser_use.server import main\n\nif __name__ == '__main__':\n    main()\n")
        env = dict(os.environ, PYTHONPATH=str(root / "src"), PYINSTALLER_CONFIG_DIR=str(build / "cache"))
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile",
            "--name", name, "--target-arch", "arm64", "--paths", str(root / "src"),
            "--distpath", str(build / "dist"), "--workpath", str(build / "work"),
            "--specpath", str(build),
            "--collect-data", "opentool_server_browser_use",
            "--collect-data", "browser_use", "--copy-metadata", "browser-use",
            "--collect-submodules", "browser_use.browser.watchdogs", str(entry),
        ], check=True, cwd=root, env=env)
        binary = build / "dist" / name
        manifest = {
            "name": name, "tag": version, "os": "macos", "cpuArch": "arm64",
            "build": {"args": {}, "runs": []},
            "run": {"envs": {}, "workdir": "build", "entrypoint": f"./{name}", "cmds": []},
        }
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            archive.writestr("Opentoolfile.json", json.dumps(manifest, indent=2) + "\n")
            archive.write(binary, f"build/{name}")
    print(output)


if __name__ == "__main__":
    main()
