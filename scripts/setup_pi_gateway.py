#!/usr/bin/env python3
"""Create/check an OS-compatible Pi venv; never install apt/pip packages here."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import venv
from uuid import uuid4


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SYSTEM_PYTHON = Path("/usr/bin/python3")


def probe_picamera2(python: Path) -> None:
    result = subprocess.run(
        [str(python), "-c", "import picamera2; from picamera2 import Picamera2; print(picamera2.__file__)"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"Picamera2 import failed in {python}:\n{result.stderr.strip()}\n"
            "Install the OS stack manually: sudo apt install python3-picamera2 python3-venv\n"
            "Use /usr/bin/python3 and a --system-site-packages venv, not a pip-only libcamera stack.\n"
            "If system Python imports successfully but the venv does not, inspect venv packages\n"
            "shadowing the OS stack (including NumPy/simplejpeg ABI conflicts); do not blindly upgrade them."
        )
    print(f"PICAMERA2_IMPORT_OK python={python} module={result.stdout.strip()}")


def prepare_venv(target: Path, *, check_only: bool = False, enable_system_packages: bool = False) -> None:
    config = target / "pyvenv.cfg"
    if not target.exists():
        if check_only:
            raise RuntimeError(f"Venv does not exist: {target}. Run this script without --check to create it.")
        venv.EnvBuilder(system_site_packages=True, symlinks=True, with_pip=True).create(target)
        print(f"VENV_CREATED path={target} include-system-site-packages=true")
        return
    if not config.is_file() or not (target / "bin/python").is_file():
        raise RuntimeError(f"Refusing to overwrite {target}: it is not an existing Python venv.")
    values = dict(
        (key.strip().lower(), value.strip().lower())
        for line in config.read_text().splitlines()
        for key, separator, value in [line.partition("=")]
        if separator
    )
    enabled = values.get("include-system-site-packages") == "true"
    # Native libcamera bindings must use the same OS Python ABI. Merely changing
    # sys.path or copying packages into a custom Python venv cannot fix that.
    result = subprocess.run(
        [str(target / "bin/python"), "-c", "import json,sys; print(json.dumps({'base':sys._base_executable,'version':list(sys.version_info[:2])}))"],
        capture_output=True, text=True, check=False,
    )
    try:
        base = json.loads(result.stdout) if result.returncode == 0 else {}
        compatible = (
            Path(base["base"]).resolve() == Path(sys._base_executable).resolve()
            and base["version"] == list(sys.version_info[:2])
        )
    except (ValueError, KeyError, TypeError):
        compatible = False
    if not compatible:
        raise RuntimeError(
            f"Venv {target} does not use this OS Python ({sys._base_executable}). "
            "Do not change its interpreter in place. Stop the gateway, keep a dependency freeze, "
            "rename this venv to a backup, then create a fresh venv with /usr/bin/python3. "
            "See docs/pi-two-shelf-setup.md. No files were changed."
        )
    if not enabled:
        if check_only or not enable_system_packages:
            raise RuntimeError(
                f"Venv {target} has include-system-site-packages=false. No files were changed. "
                "Stop the gateway, then explicitly run '/usr/bin/python3 scripts/setup_pi_gateway.py "
                "--enable-system-site-packages'. This backs up pyvenv.cfg and preserves installed packages."
            )
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = config.with_name(f"pyvenv.cfg.before-system-packages.{stamp}.{uuid4().hex[:8]}")
        shutil.copy2(config, backup)
        try:
            # No clear/upgrade/ensurepip: retain the existing interpreter ABI,
            # installed EIM/HTTP packages and durable gateway data.
            venv.EnvBuilder(system_site_packages=True, symlinks=True, with_pip=False).create(target)
        except Exception:
            shutil.copy2(backup, config)
            raise
        print(f"VENV_SYSTEM_PACKAGES_ENABLED path={target} config_backup={backup}")
    else:
        print(f"VENV_CHECK_OK path={target} include-system-site-packages=true")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Read-only checks; do not create or migrate a venv")
    parser.add_argument("--enable-system-site-packages", action="store_true", help="Explicitly migrate a same-OS-Python isolated venv; back up its config")
    parser.add_argument("--venv", type=Path, default=REPOSITORY_ROOT / ".venv")
    args = parser.parse_args()
    if args.check and args.enable_system_site_packages:
        parser.error("--check and --enable-system-site-packages are mutually exclusive")
    try:
        if sys.prefix != sys.base_prefix or Path(sys.executable).resolve() != SYSTEM_PYTHON.resolve():
            raise RuntimeError("Run this script with /usr/bin/python3, outside any venv interpreter, to use the Raspberry Pi OS bindings.")
        probe_picamera2(SYSTEM_PYTHON)  # Diagnose missing apt packages before touching a venv.
        target = args.venv.absolute()
        prepare_venv(target, check_only=args.check, enable_system_packages=args.enable_system_site_packages)
        probe_picamera2(target / "bin/python")
        print(f"Activate: source {target}/bin/activate")
        print("Existing packages were not upgraded; install gateway requirements only for a fresh environment.")
    except (RuntimeError, OSError) as exc:
        parser.exit(1, f"PI_GATEWAY_SETUP_FAILED: {exc}\n")


if __name__ == "__main__":
    main()
