from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import Path

TOTAL = 15
TASK = re.compile(r"(0[1-9]|1[0-5])-[a-z0-9_]+(?:-try[23])?")
TASK_ID = re.compile("[a-z0-9_]{1,128}")
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){1,3}")
CHIP = re.compile(r"Apple M[0-9]{1,2}(?: Pro| Max| Ultra)?")
PLATFORM_FIELDS = {"browser", "browser_version", "chip", "memory_gb", "display_pixels", "zoom_percent"}


def read(path: Path) -> bytes:
    """Read a required regular file without following a final symlink."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or unsafe evidence file {path.name}")

    return path.read_bytes()


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field in evidence")

    return fields


def document(raw: bytes) -> object:
    """Reject duplicate keys instead of validating only the last occurrence of a field."""
    return json.loads(raw, object_pairs_hook=_unique_pairs)


def catalog(folder: Path) -> list[str]:
    """Read only public task identifiers from the supplied suite manifest."""
    tasks = document(read(folder / "tasks.json"))
    if not isinstance(tasks, list) or len(tasks) != TOTAL:
        raise ValueError("Expected 15 task identifiers")
    if any(not isinstance(task, str) or not TASK_ID.fullmatch(task) for task in tasks):
        raise ValueError("Invalid task identifier")
    if len(set(tasks)) != TOTAL:
        raise ValueError("Duplicate task identifier")

    return tasks


def _positive(value: object) -> bool:
    return type(value) is int and value > 0


def declared_platform(folder: Path) -> dict[str, object]:
    """Validate the operator's hardware, browser and display declarations without querying other apps."""
    return checked_platform(document(read(folder / "platform.json")))


def checked_platform(platform: object) -> dict[str, object]:
    """Allow only the expected platform fields into evidence."""
    if not isinstance(platform, dict) or set(platform) != PLATFORM_FIELDS:
        raise ValueError("Unexpected platform fields")
    if platform["browser"] != "Google Chrome" or not VERSION.fullmatch(str(platform["browser_version"])):
        raise ValueError("Expected Google Chrome and its version")
    if not isinstance(platform["browser_version"], str) or not CHIP.fullmatch(str(platform["chip"])):
        raise ValueError("Expected the Chrome version and Apple chip name")
    zoom = platform["zoom_percent"]
    if not _positive(platform["memory_gb"]) or not _positive(zoom) or zoom != 100:
        raise ValueError("Expected memory in GB and 100 percent browser zoom")
    pixels = platform["display_pixels"]
    if not isinstance(pixels, list) or len(pixels) != 2 or not all(_positive(number) for number in pixels):
        raise ValueError("Expected display width and height in pixels")

    return platform


def declarations(folder: Path) -> dict[str, object]:
    """Freeze declared platform details and the ordered suite fingerprint."""
    digest = sha256(json.dumps(catalog(folder), separators=(",", ":")).encode()).hexdigest()
    return {"declared_platform": declared_platform(folder), "tasks_sha256": digest}


def episodes(run: Path) -> list[Path]:
    """Require distinct original episodes and contiguous retries of the same task."""
    if run.is_symlink() or not run.is_dir():
        raise ValueError("Missing or unsafe run folder")
    folders = sorted(path for path in run.iterdir() if path.is_dir())
    if any(not TASK.fullmatch(path.name) for path in folders):
        raise ValueError("Unexpected task folder")
    if any(path.is_symlink() or (path / "evidence").is_symlink() for path in folders):
        raise ValueError("Task and evidence folders cannot be links.")

    originals = [path for path in folders if "-try" not in path.name]
    if [int(path.name[:2]) for path in originals] != list(range(1, TOTAL + 1)):
        raise ValueError("Expected one full pass of 15 tasks including failures.")
    if len({path.name[3:] for path in originals}) != TOTAL:
        raise ValueError("Repeated task identifier")

    names = {path.name for path in folders}
    for name in names:
        base, _, number = name.partition("-try")
        if number and (base not in names or (number == "3" and base + "-try2" not in names)):
            raise ValueError("Unmatched task retry")

    return folders
