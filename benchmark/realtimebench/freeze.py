from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from runtime import cloud, environment, ground, look, picturebudget, preferences, support
from runtime.intelligence.policy import Policy, effective_policy, read_policy
from runtime.pictureencoding import Picture

from .budget import LIMIT
from .hosted import ceiling
from .ledger import CAMPAIGN_LIMIT
from .manifest import VERSION, checked_platform, declarations, document, read
from .routing import MODELS, pin_policy

ROOT = Path(__file__).resolve().parents[2]
AGENT = Path(__file__).with_name("airflow.toml")
LAUNCHER_SHA = "ded137a2286e44e025b09a32c206009113af2644a1ccf3d9972530b40b19f716"
LOCK = "freeze.json"
DIGEST = re.compile("[a-f0-9]{64}")
HASH_FIELDS = {"settings_sha256", "agent_sha256", "fast_sha256", "dependencies_sha256", "tasks_sha256"}
FIELDS = HASH_FIELDS | {"launcher_sha256", "revision", "python", "macos", "machine", "models", "profile", "language",
                        "confirmation", "strict", "prompts_sha256", "routing", "declared_platform", "resolution",
                        "provider_ceiling_usd"}
ROUTING = {"adaptive", "recovery", "reasoning", "latency_routing"}


def revision() -> str:
    """Refuse changes to the checkout used by the launcher."""
    if subprocess.check_output(["git", "status", "--porcelain", "-uall"], cwd=ROOT):
        raise ValueError("Use a clean checkout. Keep run files outside the checkout.")

    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def configuration(launcher: Path) -> dict[str, object]:
    """Snapshot reproducibility inputs without reading keys or storing private settings."""
    if sha256(read(launcher)).hexdigest() != LAUNCHER_SHA:
        raise ValueError("The launcher differs from c41933e3.")
    override = any(environment.variable(name) for name in ("BRAIN", "MODEL", "LOOK_MODEL", "STRICT"))
    if override or look.model() or cloud.planner_name() != "key" or not cloud.allowed():
        raise ValueError("Check the OpenRouter account, cloud consent and model overrides.")

    saved = preferences.load()
    if not look.always() or saved.mode == "guide" or saved.judge_model:
        raise ValueError("Use Act mode, pictures every turn and the default judge model.")

    folder = Path(support.APPLICATION_SUPPORT).expanduser() / support.FOLDER_NAME
    policy = read_policy(folder / "intelligence.json")
    frozen = describe(revision(), saved, effective_policy(policy, "key"))
    return {**frozen, **declarations(launcher.parent), "provider_ceiling_usd": ceiling()}


def describe(commit: str, saved: preferences.Preferences, policy: Policy) -> dict[str, object]:
    """Bind the exact code, model selection and rendering policy to a private fingerprint."""
    policy = pin_policy(policy)
    settings = json.dumps([asdict(saved), asdict(policy)], sort_keys=True).encode()
    fingerprints = {path.name: sha256(read(path)).hexdigest() for path in _prompts()}
    return {
        "revision": commit, "launcher_sha256": LAUNCHER_SHA, "agent_sha256": sha256(AGENT.read_bytes()).hexdigest(),
        "python": platform.python_version(), "macos": platform.mac_ver()[0], "machine": platform.machine(),
        "models": MODELS, "profile": policy.profile, "settings_sha256": sha256(settings).hexdigest(),
        "language": "en", "confirmation": "deny", "strict": picturebudget.strict(),
        "prompts_sha256": fingerprints, "fast_sha256": sha256(read(ROOT / "data" / "fast.yaml")).hexdigest(),
        "dependencies_sha256": sha256(read(ROOT / "uv.lock")).hexdigest(),
        "routing": {"adaptive": policy.adaptive, "recovery": policy.allow_recovery,
                    "reasoning": policy.reasoning, "latency_routing": policy.latency_routing},
    }


def _prompts() -> list[Path]:
    return sorted(path for path in (ROOT / "data" / "prompts").iterdir() if path.suffix in (".txt", ".yaml"))


def _check_integrity(frozen: dict[str, object]) -> None:
    prompts = frozen["prompts_sha256"]
    if not isinstance(prompts, dict) or prompts.keys() != {path.name for path in _prompts()}:
        raise ValueError("Invalid prompt fingerprints")
    hashes = [frozen[name] for name in HASH_FIELDS] + list(prompts.values())
    if any(not isinstance(digest, str) or not DIGEST.fullmatch(digest) for digest in hashes):
        raise ValueError("Invalid configuration fingerprint")
    if not isinstance(frozen["revision"], str) or not re.fullmatch("[a-f0-9]{40}", frozen["revision"]):
        raise ValueError("Invalid commit")
    if frozen["models"] != MODELS or frozen["launcher_sha256"] != LAUNCHER_SHA:
        raise ValueError("Unexpected models or launcher")


def checked_freeze(raw: bytes) -> dict[str, object]:
    """Validate public freeze fields before they enter an archive."""
    frozen = document(raw)
    if not isinstance(frozen, dict) or set(frozen) != FIELDS:
        raise ValueError("Unexpected configuration fields")
    _check_integrity(frozen)
    checked_platform(frozen["declared_platform"])
    if frozen["machine"] != "arm64" or frozen["profile"] != "balanced" or frozen["language"] != "en":
        raise ValueError("Unsupported desktop configuration")
    if frozen["confirmation"] != "deny" or type(frozen["strict"]) is not bool:
        raise ValueError("Invalid execution policy")
    if any(not isinstance(frozen[key], str) or not VERSION.fullmatch(frozen[key]) for key in ("macos", "python")):
        raise ValueError("Invalid software version")

    routing, size = frozen["routing"], frozen["resolution"]
    if not isinstance(routing, dict) or routing.keys() != ROUTING:
        raise ValueError("Invalid routing policy")
    if any(type(flag) is not bool for flag in routing.values()):
        raise ValueError("Invalid routing policy")
    if type(frozen["provider_ceiling_usd"]) is not int or frozen["provider_ceiling_usd"] not in (LIMIT, CAMPAIGN_LIMIT):
        raise ValueError("Unexpected hosted budget")
    if not isinstance(size, list) or len(size) != 3 or any(not ground.is_finite(side) or side <= 0 for side in size):
        raise ValueError("Invalid resolution")

    return frozen


def resolution(picture: Picture) -> list[float]:
    """Measure the window in points and its capture scale from the verified planner frame."""
    geometry = picture.geometry
    if not geometry or not ground.is_frame(geometry.window_frame) or not geometry.scale:
        raise ValueError("Missing Chrome window geometry.")

    return [*geometry.window_frame[2:], geometry.scale]


def verify(folder: Path) -> dict[str, object]:
    """Check the original freeze before a pass and before each desktop episode."""
    frozen = checked_freeze(read(folder / LOCK))
    if frozen != dict(configuration(folder / "launch.py"), resolution=frozen["resolution"]):
        raise ValueError("Configuration changed since preflight.")

    return frozen


def task_folder() -> Path:
    """Use only the lock explicitly passed by the run command."""
    folder = os.getenv("AIRFLOW_BENCH_FOLDER")
    if not folder or not Path(folder).is_absolute() or sys.platform != "darwin":
        raise ValueError("Use the macOS preflight and launcher.")

    return Path(folder)
