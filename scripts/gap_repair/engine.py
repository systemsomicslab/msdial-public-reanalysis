"""Builds csharp/ once and runs it on a unit.

The rule needs .NET Framework 4.8, as the MS-DIAL Console: only there a height, a class mean and a signal-to-noise
ratio are written with the same digits as in the table that is corrected. The build is kept outside the checkout, in a
folder named by the check sum of the sources.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

SOURCES = Path(__file__).resolve().parent / "csharp"
EXECUTABLE = "GapRepair.exe"
REFUSED = 3


class EngineError(RuntimeError):
    """The unit was not repaired. refused: its files do not fit together, so another try gives the same."""

    def __init__(self, message: str, refused: bool = False) -> None:
        super().__init__(message)
        self.refused = refused


def source_files() -> list[Path]:
    return sorted(path for path in SOURCES.iterdir() if path.suffix in (".cs", ".csproj", ".config"))


@functools.cache
def source_sha256() -> str:
    digest = hashlib.sha256()
    for path in source_files():
        # Line ends follow the checkout's settings and say nothing about the program.
        digest.update(path.name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def build(cache: Path) -> Path:
    """The program built from the sources of this checkout."""
    target = cache / f"engine-{source_sha256()[:16]}"
    if (target / EXECUTABLE).is_file():
        return target / EXECUTABLE
    if os.name != "nt" or not shutil.which("dotnet"):
        raise EngineError("building the program needs Windows and the .NET SDK (dotnet) on the PATH")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="build-", dir=cache, ignore_cleanup_errors=True) as folder:
        for path in source_files():
            shutil.copy2(path, folder)
        made = subprocess.run(
            ["dotnet", "build", "GapRepair.csproj", "-c", "Release", "-o", "out", "-m:4", "-nologo", "-v", "quiet", "-nodeReuse:false"],
            cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        if made.returncode or not (Path(folder) / "out" / EXECUTABLE).is_file():
            raise EngineError("the program could not be built:\n" + (made.stdout + made.stderr).strip()[-2000:])
        ready = cache / f"ready-{uuid.uuid4().hex}"
        shutil.copytree(Path(folder) / "out", ready)
    try:
        ready.rename(target)
    except OSError:
        shutil.rmtree(ready, ignore_errors=True)  # another process built the same meanwhile
        if not (target / EXECUTABLE).is_file():
            raise
    return target / EXECUTABLE


def run(executable: Path, output: Path, destination: Path, threads: int, tool: str) -> dict[str, Any]:
    """Correct the tables of one unit into destination. The program ends with this process: it watches its input."""
    process = subprocess.Popen(
        [str(executable), str(output), str(destination), str(threads), tool, "end-with-input"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        # communicate() would close the input at once.
        import threading
        errors: list[bytes] = []
        reader = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
        reader.start()
        answer = process.stdout.read()
        code = process.wait()
        reader.join()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()
    message = b"".join(errors).decode("utf-8", "replace").strip()
    if code:
        raise EngineError(message or f"the program ended with code {code}", refused=code == REFUSED)
    return json.loads(answer.decode("utf-8"))
