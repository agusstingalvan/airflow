from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from runtime import cloud, environment, ground, look, picturebudget, preferences, support
from runtime.intelligence.policy import Policy, read_policy, recommended
from runtime.pictureencoding import Picture

ROOT = Path(__file__).resolve().parents[2]
AGENT = Path(__file__).with_name("airflow.toml")
LAUNCHER_SHA = "ded137a2286e44e025b09a32c206009113af2644a1ccf3d9972530b40b19f716"
MODELS = {"precise": "openai/gpt-6.3-astra", "fast": "deepseek/deepseek-v4.1-flash-1214:nitro",
          "balanced": "openai/gpt-6.2-sol"}
LOCK = "freeze.json"


def revision() -> str:
    """Refuse changes to the checkout used by the launcher."""
    if subprocess.check_output(["git", "status", "--porcelain", "-uall"], cwd=ROOT):
        raise ValueError("Use a clean checkout. Keep run files outside the checkout.")

    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def validate_policy(policy: Policy) -> None:
    """Keep the Precision routing rules and the account's own spending limits."""
    expected = Policy(primary="key", profile="precise", limit_cents=policy.limit_cents,
                      alert_percent=policy.alert_percent)
    if policy != expected or any(recommended("key", tier) != model for tier, model in MODELS.items()):
        raise ValueError("Use OpenRouter, Automatic, Precision and default routing without fallback.")


def configuration(launcher: Path) -> dict[str, object]:
    """Snapshot reproducibility inputs without reading keys or storing private settings."""
    if sha256(launcher.read_bytes()).hexdigest() != LAUNCHER_SHA:
        raise ValueError("The launcher differs from c41933e3.")
    override = any(environment.variable(name) for name in ("BRAIN", "MODEL", "LOOK_MODEL", "STRICT"))
    if override or look.model() or cloud.planner_name() != "key" or not cloud.allowed():
        raise ValueError("Check the OpenRouter account, cloud consent and model overrides.")

    saved = preferences.load()
    if not look.always() or saved.mode == "guide" or saved.judge_model:
        raise ValueError("Use Act mode, pictures every turn and the default judge model.")

    folder = Path(support.APPLICATION_SUPPORT).expanduser() / support.FOLDER_NAME
    policy = read_policy(folder / "intelligence.json")
    return describe(revision(), saved, policy)


def describe(commit: str, saved: preferences.Preferences, policy: Policy) -> dict[str, object]:
    """Bind the exact code, model selection and rendering policy to a private fingerprint."""
    validate_policy(policy)
    settings = json.dumps([asdict(saved), asdict(policy)], sort_keys=True).encode()
    return {
        "revision": commit, "launcher_sha256": LAUNCHER_SHA, "agent_sha256": sha256(AGENT.read_bytes()).hexdigest(),
        "python": platform.python_version(), "macos": platform.mac_ver()[0], "machine": platform.machine(),
        "models": MODELS, "profile": policy.profile, "settings_sha256": sha256(settings).hexdigest(),
        "language": "en", "confirmation": "deny", "strict": picturebudget.strict(),
    }


def resolution(picture: Picture) -> list[float]:
    """Measure the window in points and its capture scale from the verified planner frame."""
    geometry = picture.geometry
    if not geometry or not ground.is_frame(geometry.window_frame) or not geometry.scale:
        raise ValueError("Missing Chrome window geometry.")

    return [*geometry.window_frame[2:], geometry.scale]


def verify(folder: Path) -> dict[str, object]:
    """Check the original freeze before a pass and before each desktop episode."""
    frozen = json.loads((folder / LOCK).read_text(encoding="utf-8"))
    if not isinstance(frozen, dict) or not isinstance(frozen.get("resolution"), list):
        raise ValueError("Missing resolution in the freeze.")
    if frozen != dict(configuration(folder / "launch.py"), resolution=frozen["resolution"]):
        raise ValueError("Configuration changed since preflight.")

    return frozen


def task_lock() -> dict[str, object]:
    """Use only the lock explicitly passed by the run command."""
    folder = os.getenv("AIRFLOW_BENCH_FOLDER")
    if not folder or not Path(folder).is_absolute() or sys.platform != "darwin":
        raise ValueError("Use the macOS preflight and launcher.")

    return verify(Path(folder))
