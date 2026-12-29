from __future__ import annotations

import argparse
import getpass
import os
import runpy
import sys
import warnings
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

from benchmark.isolation import environment

from .budget import account
from .freeze import AGENT, LAUNCHER_SHA, ROOT, verify
from .hosted import Start, ceiling, next_start
from .manifest import read


def _run(path: str) -> None:
    if sha256(read(Path(path))).hexdigest() != LAUNCHER_SHA:
        raise ValueError("The launcher changed after preflight.")

    runpy.run_path(path, run_name="__main__")


def invoke(start: Start, address: str, runner: Callable[[str], None]) -> None:
    """Expose the watch URL to the pinned launcher's Python parser only, never to a new process."""
    launcher = str(start.folder / "launch.py")
    settings = {
        "AIRFLOW_BENCH_FOLDER": str(start.folder), "AIRFLOW_BENCH_PHASE": f"run{start.number}",
        "PYTHONPATH": str(ROOT), "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
    }
    start.reserve()
    previous = sys.argv
    with environment(settings):
        try:
            sys.argv = [launcher, address, "--agent", str(AGENT), "--runs", str(start.folder / "runs")]
            runner(launcher)
        except SystemExit as error:
            if error.code != 0:
                raise SystemExit(error.code if type(error.code) is int else "Official launcher failed.") from None
        finally:
            sys.argv = previous

    start.complete()


def launch(folder: Path) -> None:
    """Start one verified hosted pass using the next available spending phase."""
    if sys.platform != "darwin" or not sys.stdin.isatty():
        raise ValueError("Use a private terminal on the prepared Mac.")

    ceiling()
    verify(folder)
    account(folder)
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        address = getpass.getpass("Paste the private run URL including #watch= and press Return: ")

    start = next_start(folder, address)
    verify(folder)
    invoke(start, address, _run)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    launch(parser.parse_args().folder.absolute())
