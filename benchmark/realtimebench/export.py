from __future__ import annotations

import argparse
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

from PIL import Image

from . import timeline
from .freeze import LOCK, checked_freeze
from .manifest import document, episodes, read


@dataclass(frozen=True)
class Recording:
    hashes: dict[str, str]
    trajectory: str | None
    interrupted: bool
    saved: int
    review: bool

    def claim(self, seen: set[str]) -> None:
        """Reject replayed events across tasks, retries and passes."""
        if self.trajectory is None:
            return
        if self.trajectory in seen:
            raise ValueError("A recorded trajectory appears more than once. Preserve all attempts for review.")

        seen.add(self.trajectory)


def _write(archive: ZipFile | None, path: str, content: bytes) -> str:
    if archive is not None:
        archive.writestr(path, content)

    return sha256(content).hexdigest()


def _fingerprint(trajectory: bytes) -> str | None:
    if not trajectory:
        return None

    digest = sha256()
    for line in trajectory.splitlines():
        digest.update(json.dumps(document(line), sort_keys=True, allow_nan=False, separators=(",", ":")).encode())
        digest.update(b"\n")

    return digest.hexdigest()


def inspect_recording(folder: Path, frozen: bytes, archive: ZipFile | None = None) -> Recording:
    """Check the complete recording, optionally writing the same validated bytes to an archive."""
    evidence = folder / "evidence"
    if read(evidence / LOCK) != frozen:
        raise ValueError(f"Unsafe path or inconsistent freeze in {folder.name}")

    summary = read(evidence / "summary.json")
    counts = timeline.summary(summary)
    trajectory = read(evidence / "trajectory.jsonl")
    images = timeline.validate(trajectory, counts)
    if counts["failed"] or counts["changed"] or counts["dropped"]:
        raise ValueError(f"Recording loss or configuration drift in {folder.name}. Keep the originals for review.")

    prefix = folder.name + "/"
    hashes = {"summary.json": _write(archive, prefix + "summary.json", summary),
              "trajectory.jsonl": _write(archive, prefix + "trajectory.jsonl", trajectory)}
    for name in images:
        content = read(evidence / name)
        try:
            with Image.open(BytesIO(content), formats=["JPEG"]) as picture:
                picture.load()
        except OSError as error:
            raise ValueError(f"Unreadable capture in {folder.name}") from error

        hashes[name] = _write(archive, prefix + name, content)

    review = bool(counts["missing"] or counts["interrupted"] or not images or not counts["actions"])
    return Recording(hashes, _fingerprint(trajectory), counts["interrupted"], len(images), review)


@contextmanager
def private_archive(destination: Path) -> Iterator[ZipFile]:
    """Publish an archive locally only after a complete write without overwriting an existing file."""
    with NamedTemporaryFile(dir=destination.parent, delete_on_close=False) as output:
        with ZipFile(output, "w") as archive:
            yield archive
        output.close()
        os.link(output.name, destination)


def export(run: Path, destination: Path) -> list[str]:
    """Package a whole launcher pass without prompts, raw logs, settings files or watch keys."""
    folders = episodes(run)
    frozen = read(folders[0] / "evidence" / LOCK)
    checked_freeze(frozen)
    tasks: dict[str, dict[str, object]] = {}
    seen: set[str] = set()
    with private_archive(destination) as archive:
        archive.writestr(LOCK, frozen)
        for path in folders:
            recording = inspect_recording(path, frozen, archive)
            recording.claim(seen)
            tasks[path.name] = {"sha256": recording.hashes, "review": recording.review}

        archive.writestr("manifest.json", json.dumps(tasks, sort_keys=True, indent=2))

    return [name for name, task in tasks.items() if task["review"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("archive", type=Path)
    arguments = parser.parse_args()
    review = export(arguments.run, arguments.archive)
    print(f"Archive ready for private review. Flagged tasks {review}")
