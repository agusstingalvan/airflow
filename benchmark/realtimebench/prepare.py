from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from benchmark.desktop import DesktopTab
from runtime import axtree, documentview, host, look, providers
from runtime.picturebudget import PictureBudget

from .budget import BINDING, account
from .freeze import LOCK, checked_freeze, configuration, resolution
from .hosted import ceiling, completed
from .record import Recorder


def check_capture(folder: Path) -> list[float]:
    """Exercise the Mac capture and evidence writer without starting a task or calling a model."""
    reader = axtree.make_reader()
    snapshot = documentview.read(reader)
    tab = DesktopTab.from_snapshot(snapshot)
    if not tab or urlsplit(tab.binding.url).path.rstrip("/") != "/test" or not tab.current(reader, reader.ax):
        raise ValueError("Bring the official HTTPS test setup page to the front in Chrome.")

    pictures = look.PictureRequest(documentview.DocumentScreen(reader, look.is_enabled), PictureBudget(1))
    try:
        picture = pictures.take(snapshot)
        if not picture or not pictures.ok_to_send(snapshot, picture) or not tab.current(reader, reader.ax):
            raise ValueError("Cannot verify a picture of the selected Chrome page.")

        with TemporaryDirectory(dir=folder) as scratch:
            recorder = Recorder(Path(scratch) / "probe", lambda: None)
            recorder.start()
            recorder.observe(snapshot, picture)
            recorder.close(False)
            if recorder.failed or recorder.saved != 1:
                raise ValueError("Cannot save a cropped page picture. Check the window and permissions.")

        return resolution(picture)
    finally:
        pictures.close()


def prepare(folder: Path) -> None:
    """Create the local lock once and never replace an existing configuration."""
    if sys.platform != "darwin":
        raise ValueError("Preflight requires the target Mac.")

    ceiling()
    if completed(folder) or (folder / LOCK).exists() or (folder / BINDING).exists():
        raise ValueError("A freeze already exists. Keep this directory for its three runs.")

    frozen = configuration(folder / "launch.py")
    permissions = host.current().permissions.status()
    for name in ("accessibility", "input_monitoring", "screen_recording"):
        if permissions.get(name) is not True:
            raise ValueError(f"Check Terminal permission for {name}.")

    provider = providers.choose("key")
    if not provider or not provider.usable():
        raise ValueError("Configure the OpenRouter account on this Mac.")

    digest = account(folder, prepare=True)
    print("Bring the Chrome guest window with https://realtimeagents.org/test/ to the front in 8 seconds.", flush=True)
    time.sleep(8)
    frozen["resolution"] = check_capture(folder)
    checked_freeze(json.dumps(frozen, allow_nan=False).encode())
    with (folder / BINDING).open("x", encoding="ascii") as binding:
        binding.write(digest)
    with (folder / LOCK).open("x", encoding="utf-8") as output:
        json.dump(frozen, output, indent=2, sort_keys=True)
    print(f"Preflight passed. Window width, height and scale {frozen['resolution']}")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    prepare(parser.parse_args().folder.absolute())
