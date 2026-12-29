from __future__ import annotations

import json
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from .billing import ATTEMPTS, LAUNCHER_USAGE, checked_usage
from .export import inspect_recording
from .freeze import LOCK, checked_freeze
from .manifest import catalog, declarations, episodes, read


def _canonical(fields: dict[str, object]) -> bytes:
    return json.dumps(fields, sort_keys=True, allow_nan=False).encode()


@dataclass
class History:
    frozen: bytes
    tasks: set[str]
    trajectories: set[str] = field(default_factory=set)
    previous: str | None = None

    def seal(self, run: Path, identifier: str) -> str:
        """Bind every start to its pass, previous closure, policy, recording and inference receipts."""
        starts = episodes(run)
        if {path.name[3:] for path in starts if "-try" not in path.name} != self.tasks:
            raise ValueError("Episodes differ from the declared task catalog")

        latest = {path.name.partition("-try")[0]: path for path in starts}
        final_starts = set(latest.values())
        artifacts = {path.name: self._artifacts(path, path in final_starts) for path in starts}
        content = {"run_id": identifier, "directory": run.name, "previous": self.previous,
                   "freeze": sha256(self.frozen).hexdigest(), "starts": artifacts}
        self.previous = sha256(_canonical(content)).hexdigest()

        return identifier + "\n" + self.previous

    def _artifacts(self, path: Path, final: bool) -> dict[str, str]:
        recording = inspect_recording(path, self.frozen)
        recording.claim(self.trajectories)
        if not recording.saved and (not recording.interrupted or final):
            raise ValueError(f"No usable screenshot in {path.name}. Keep the originals for review.")

        usage = checked_usage(path)

        return {**recording.hashes, ATTEMPTS: sha256(read(path / ATTEMPTS)).hexdigest(),
                LAUNCHER_USAGE: sha256(usage).hexdigest()}


def verify_history(folder: Path, runs: dict[Path, str]) -> History:
    """Rebuild the local chain without reading verdicts, prompts, watch keys or raw logs."""
    frozen = checked_freeze(read(folder / LOCK))
    if any(frozen.get(key) != value for key, value in declarations(folder).items()):
        raise ValueError("Series declarations differ from the freeze")

    history = History(_canonical(frozen), set(catalog(folder)))
    for number, (run, identifier) in enumerate(runs.items(), 1):
        expected = history.seal(run, identifier)
        if read(folder / f"pass-{number}.closed") != expected.encode("ascii"):
            raise ValueError("A closed pass changed. Preserve all files for review.")

    return history
