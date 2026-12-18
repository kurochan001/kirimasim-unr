"""Running the verifiers and the simulator as child processes (spec BMC-01.2).

Arguments are passed as a list and never through a shell. Each run gets its
own process group, so that a time limit or an interrupt stops the children
too (the fork's CLI starts the InFormal shell as a child). Whatever is left of
the group when its leader has ended is killed as well: a child that outlives
the run could still write into evidence that is already hashed.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .errors import UnrError
from .jsonutil import sha256_hex

KILL_GRACE_S = 2.0


@dataclass(frozen=True)
class Execution:
    argv: tuple[str, ...]
    returncode: int | None  # None when the time limit stopped the run.
    timed_out: bool
    duration_s: float

    def record(self) -> dict:
        return {
            "argv": list(self.argv),
            "exit_code": self.returncode,
            "timed_out": self.timed_out,
            "duration_s": round(self.duration_s, 3),
        }


def _signal_group(process: subprocess.Popen, sig: int) -> None:
    """Signal the group of ``run``'s process, which is its leader: the group ID is its process ID."""
    try:
        os.killpg(process.pid, sig)
    except OSError:
        pass  # Nothing is left of it.


def _stop_group(process: subprocess.Popen) -> None:
    """Ask the group to end, then kill what remains, also when only its leader obeyed."""
    _signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=KILL_GRACE_S)
    except subprocess.TimeoutExpired:
        pass
    _signal_group(process, signal.SIGKILL)
    process.wait()


def run(argv: list[str], cwd: Path, timeout_s: float, stdout: Path, stderr: Path,
        display_argv: list[str] | None = None) -> Execution:
    """Run ``argv`` in ``cwd`` with its output in two files.

    ``display_argv`` is what the evidence records, so that absolute paths of
    the person's machine can be left out where they are not needed.
    """
    start = time.monotonic()
    with open(stdout, "xb") as out, open(stderr, "xb") as err:
        try:
            process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       start_new_session=True)
        except OSError as error:
            raise UnrError(f"{argv[0]} を起動できません（{error.strerror}）") from None
        try:
            returncode: int | None = process.wait(timeout=timeout_s)
            timed_out = False
            _signal_group(process, signal.SIGKILL)
        except subprocess.TimeoutExpired:
            _stop_group(process)
            returncode, timed_out = None, True
        except BaseException:
            _stop_group(process)
            raise
    return Execution(tuple(display_argv or argv), returncode, timed_out, time.monotonic() - start)


def file_identity(path: Path) -> dict:
    """The path and content hash of an executable, for the evidence and the keys."""
    return {"path": str(path), "sha256": sha256_hex(path.read_bytes())}
