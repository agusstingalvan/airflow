from __future__ import annotations

import argparse
import json
import os
import re
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

from PIL import Image

from .freeze import LOCK

TASK = re.compile(r"(0[1-9]|1[0-5])-[a-z0-9_]+(?:-try[23])?")
TOTAL = 15


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or unsafe evidence file {path.name}")

    return path.read_bytes()


def _trajectory(raw: bytes) -> tuple[list[str], int]:
    images: list[str] = []
    turns = steps = 0
    for line in raw.splitlines():
        event = json.loads(line)
        if event["event"] == "turn":
            turns += 1
            if "image" in event:
                name = f"{turns:06d}.jpg"
                if event["image"] != name:
                    raise ValueError("Invalid screenshot reference")
                images.append(name)
        elif event["event"] == "action":
            steps += 1
            if not turns or event["step"] != steps:
                raise ValueError("Out-of-order action")
        else:
            raise ValueError("Invalid trajectory event")
        if event["turn"] != turns:
            raise ValueError("Out-of-order turn")

    return images, steps


def _write(archive: ZipFile, path: str, content: bytes) -> str:
    archive.writestr(path, content)
    return sha256(content).hexdigest()


def _episode(archive: ZipFile, folder: Path, frozen: bytes) -> dict[str, object]:
    evidence = folder / "evidence"
    if _read(evidence / LOCK) != frozen:
        raise ValueError(f"Unsafe path or inconsistent freeze in {folder.name}")

    summary = _read(evidence / "summary.json")
    counts = json.loads(summary)
    trajectory = _read(evidence / "trajectory.jsonl")
    images, steps = _trajectory(trajectory)
    if counts["failed"] or counts["changed"] or counts["dropped"]:
        raise ValueError(f"Recording loss or configuration drift in {folder.name}. Keep the originals for review.")
    expected = (len(images), steps, len(images) + counts["missing"])
    if (counts["saved"], counts["actions"], counts["turns"]) != expected:
        raise ValueError(f"Evidence counts differ in {folder.name}")

    prefix = folder.name + "/"
    hashes = {"summary.json": _write(archive, prefix + "summary.json", summary),
              "trajectory.jsonl": _write(archive, prefix + "trajectory.jsonl", trajectory)}
    for name in images:
        content = _read(evidence / name)
        with Image.open(BytesIO(content), formats=["JPEG"]) as picture:
            picture.load()
        hashes[name] = _write(archive, prefix + name, content)

    return {"sha256": hashes, "review": bool(counts["missing"] or counts["interrupted"] or not images or not steps)}


def export(run: Path, destination: Path) -> list[str]:
    """Package a whole launcher pass without prompts, raw logs, settings files or watch keys."""
    folders = sorted(path for path in run.iterdir() if path.is_dir())
    if run.is_symlink() or any(not TASK.fullmatch(path.name) for path in folders):
        raise ValueError("Unexpected task folder")
    originals = [path for path in folders if "-try" not in path.name]
    if [int(path.name[:2]) for path in originals] != list(range(1, TOTAL + 1)):
        raise ValueError("Expected one full pass of 15 tasks including failures.")

    if any(path.is_symlink() or (path / "evidence").is_symlink() for path in folders):
        raise ValueError("Task and evidence folders cannot be links.")

    frozen = _read(originals[0] / "evidence" / LOCK)
    with NamedTemporaryFile(dir=destination.parent, delete_on_close=False) as output:
        with ZipFile(output, "w") as archive:
            archive.writestr(LOCK, frozen)
            tasks = {path.name: _episode(archive, path, frozen) for path in folders}
            archive.writestr("manifest.json", json.dumps(tasks, sort_keys=True, indent=2))

        output.close()
        os.link(output.name, destination)

    return [name for name, task in tasks.items() if task["review"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("archive", type=Path)
    arguments = parser.parse_args()
    review = export(arguments.run, arguments.archive)
    print(f"Archive ready for private review. Flagged tasks {review}")
