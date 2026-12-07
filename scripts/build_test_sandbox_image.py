#!/usr/bin/env python3
"""Build a minimal local ``python@sha256:...`` image for sandbox tests.

For hosts that cannot pull the pinned image (air-gapped CI, restricted
proxies). The image is assembled from the *host* interpreter, imported into
Docker and tagged ``python:replay-local``. Its content digest is printed as a
``python@sha256:...`` reference; export it as ``REPLAY_SANDBOX_IMAGE``.

This is a test aid, not a release image. Linux + a running Docker engine only.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

_PRUNE = {
    "test",
    "tests",
    "idlelib",
    "tkinter",
    "turtledemo",
    "ensurepip",
    "site-packages",
    "__pycache__",
    "lib2to3",
    "distutils",
}


def _copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(
        src,
        dst,
        symlinks=True,
        ignore=lambda _d, names: [n for n in names if n in _PRUNE],
    )


def _libs(binary: str) -> list[Path]:
    out = subprocess.run(["ldd", binary], capture_output=True, text=True, check=True).stdout
    found = [Path(tok) for line in out.splitlines() for tok in line.split() if tok.startswith("/")]
    return found


def main() -> int:
    if not sys.platform.startswith("linux"):
        print("Linux only", file=sys.stderr)
        return 2
    exe = Path(os.path.realpath(sys.executable))
    stdlib = Path(sysconfig.get_path("stdlib"))
    ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    with tempfile.TemporaryDirectory(prefix="replay-image-") as tmp:
        root = Path(tmp) / "rootfs"
        for d in ("usr/local/bin", "usr/local/lib", "tmp", "workspace", "lib64"):
            (root / d).mkdir(parents=True)
        (root / "tmp").chmod(0o1777)
        shutil.copy2(exe, root / "usr/local/bin" / exe.name)
        for alias in ("python", "python3", ver):
            link = root / "usr/local/bin" / alias
            if not link.exists():
                link.symlink_to(exe.name)
        _copy_tree(stdlib, root / "usr/local/lib" / ver)
        (root / "usr/local/lib" / ver / "site-packages").mkdir(exist_ok=True)
        for lib in {*_libs(str(exe)), Path("/lib64/ld-linux-x86-64.so.2")}:
            if lib.exists():
                dest = root / str(lib).lstrip("/")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(lib.resolve(), dest)
        tar = subprocess.Popen(["tar", "-C", str(root), "-c", "."], stdout=subprocess.PIPE)
        subprocess.run(
            [
                "docker",
                "import",
                "--change",
                "ENV PATH=/usr/local/bin:/usr/bin LD_LIBRARY_PATH=/usr/local/lib",
                "--change",
                'CMD ["python3"]',
                "-",
                "python:replay-local",
            ],
            stdin=tar.stdout,
            check=True,
            capture_output=True,
        )
        tar.wait()
    image_id = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", "python:replay-local"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    print(f"python@{image_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
