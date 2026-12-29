from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
from pathlib import Path

from .budget import account
from .freeze import AGENT, ROOT, verify

RUN = re.compile(r"https://(?:www\.)?realtimeagents\.org/arena/run/[0-9a-f]{16}/?#watch=[0-9a-f]{48}")


def launch(folder: Path) -> None:
    """Start one verified pass without putting the watch key in shell history."""
    if sys.platform != "darwin" or not sys.stdin.isatty():
        raise ValueError("Use a private terminal on the prepared Mac.")

    verify(folder)
    account(folder)
    address = getpass.getpass("Paste the private run URL including #watch= and press Return: ")
    if not RUN.fullmatch(address):
        raise ValueError("Expected an official Realtime-Bench run URL.")

    os.environ["AIRFLOW_BENCH_FOLDER"] = str(folder)
    os.environ["PYTHONPATH"] = str(ROOT)
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
    os.execv(sys.executable, [sys.executable, "-P", str(folder / "launch.py"), address, "--agent", str(AGENT),
                              "--runs", str(folder / "runs")])


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    launch(parser.parse_args().folder.resolve())
