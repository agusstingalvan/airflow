# Realtime-Bench 1.5 desktop evidence

The [hosted evaluation](https://github.com/RealtimeAgents/Realtime-Bench/blob/c41933e3b2ff5709f5099338a71ccee0e55358fd/docs/submit.md)
automatically sends video, events and results to the organizers. With this launcher configuration
it also reports model names, token counts and available costs. Obtain authorization for that
transfer **before opening a run**. Use the local interactive preview for private diagnostics.
The preview has no official referee. Keep diagnostic artifacts outside the hosted series.

Use a clean pinned checkout with the existing Python environment, a dedicated macOS account
without personal data, a single Chrome guest window at 100% zoom, and Accessibility, Screen
Recording and Input Monitoring for the invoking terminal. Keep the same hardware, OS, browser,
display, window geometry, zoom and configuration.

## Spending limits

A hosted series requires one dedicated [OpenRouter key](https://openrouter.ai/settings/keys)
with a lifetime credit limit, no reset and no BYOK. Configure it via Airflow on the dedicated
account. Unset `OPENROUTER_API_KEY`. Keep the key and its limit unchanged throughout the series.
The default maximum provider limit is USD 15 for the entire series. For a larger approved
campaign, set `AIRFLOW_BENCH_SERIES_BUDGET=70` in the shell before preparation and every launch.
This accepts a key capped at up to USD 70. Lower provider and product limits still apply.

Before each request a local SQLite ledger reserves a conservative ceiling for the chosen tariff,
including retries and judge calls. The diagnostic pool is USD 10 and passes 1, 2 and 3 each have
USD 20. The combined campaign ceiling is USD 70. Price filters, a fixed endpoint, the original
key fingerprint and a model allowlist apply at the HTTP boundary. A picture reserves the model's
full context until a receipt arrives. Missing usage leaves the reservation in place. A rejected
reservation stops inference. Keep the private ledger, key binding and run folders together.
The provider allowance is checked before a task and requires more than USD 0.50 remaining.

Only a private diagnostic process may set `AIRFLOW_BENCH_LOCAL_BUDGET=1` and
`AIRFLOW_BENCH_PHASE=diagnostic`. This permits a daily provider limit and enforces the USD 10
pool locally under `~/.airflow/realtimebench`. Its ledger is separate from the hosted key.
Do not delete or replace a ledger during a campaign. The hosted launcher rejects local mode.

## Model policy

The desktop process uses the normal Airflow task session with visual planning, accessibility,
local event waits, motion controllers, verification and guide enforcement. It preserves the
original launcher instruction. The typed task bypasses microphone transcription. Page scope
limits the planner view to the bound document. Input requires the same window and document.
Keyboard events require page focus, and timed clicks require a verified native canvas. Risky
actions are denied. These guards still require an isolated desktop.

The fixed policy uses DeepSeek V4.1 Flash 1214 Nitro for ordinary and quiet turns and the cloud
judge. On a quiet turn, a proposed action is checked again by the task route. GPT-6.2 Sol handles
time-sensitive decisions and open-ended activities subject to local motion and watch routing.
Claude Sonnet 5.6 is the configured recovery model when eligible. Explicit priority service,
adaptive model selection and backup providers are disabled. The model IDs, prompt hashes and
policy are captured at preflight. Provider-side model changes remain outside the local freeze.

## Prepare one hosted series

Save the [pinned version 2 launcher](https://github.com/RealtimeAgents/Realtime-Bench/blob/19a84675e49c1ee554c1bbbfab05f9bbdd36398e/examples/desktop_agents/launch.py)
unchanged as `~/realtime-bench/launch.py`. Create these two declarations in that private folder.

- `tasks.json` contains a JSON array of the 15 unique task IDs from the
  [public catalog](https://github.com/RealtimeAgents/Realtime-Bench/blob/c41933e3b2ff5709f5099338a71ccee0e55358fd/realtime_tasks/sets/public.yaml)
  in suite order.
- `platform.json` describes the actual machine and browser. Replace every example value below.

```json
{
  "chip": "Apple M3 Pro",
  "memory_gb": 36,
  "browser": "Google Chrome",
  "browser_version": "159.0.8154.113",
  "zoom_percent": 100,
  "display_pixels": [3024, 1964]
}
```

Use Act mode, the default judge model and pictures on every turn. Remove model and policy
overrides. With authorization to use the hosted route, open the [setup page](https://realtimeagents.org/test/).
Run preflight once and return to the verified Chrome window during the eight-second countdown.

```bash
.venv/bin/python -m benchmark.realtimebench.prepare "$HOME/realtime-bench"
```

Preparation checks permissions, account, checkout, launcher, policy, capture and asynchronous
storage. It records window dimensions in points and capture scale, discards the probe and writes
`freeze.json`. Browser version, hardware and zoom are operator declarations. Recheck them before
each pass. The command posts no input and requests no model inference.

## Launch and review

The [official file reader](https://github.com/RealtimeAgents/Realtime-Bench/blob/19a84675e49c1ee554c1bbbfab05f9bbdd36398e/examples/desktop_agents/README.md#tokens-and-cost)
uses `launcher-usage.jsonl` after each start. Airflow keeps its direct provider connection and
records one line per request, including retries and judge calls. The launcher receives model names
and reported usage only. It skips lines without positive token counts. Compare the private
`attempt_count`, `uncounted_attempts` and `unpriced_attempts` with the hosted totals before
reporting costs. Missing charges retain their reservations. Cached and reasoning tokens are
subsets of the input and output totals. Each closure checks the file against `attempts.json`.
Never change launcher versions within a series.

Start a fresh hosted run for each pass, share only the test tab and follow the setup instructions
up to the first task. Invoke this command once per pass. Enter the private run URL including
its watch key at the hidden prompt. Return to the test tab during the countdown.

```bash
.venv/bin/python -m benchmark.realtimebench.launch "$HOME/realtime-bench"
```

The wrapper checks the pinned launcher before running it in process. The watch URL stays out of
shell history and operating system process arguments. Preserve all pass markers and attempts.
Ctrl+C stops the launcher. A missing closure marker or incomplete pass blocks the next launch.
Review interruptions before continuing and never discard a failed task.

Each closure binds the full run ID, previous closure, configuration, attempts, timestamped
trajectories, summaries and screenshots to a local SHA-256 digest. The final start of each task
requires a usable screenshot. Keep earlier interrupted starts even when they have no screenshot.
The next launch and series export recheck the chain. An older closure without a digest, changed
files or a repeated trajectory require review. This local check cannot authenticate an organizer
or detect deliberate reconstruction of the entire series.

Save the external results as `runs/PASS_DIRECTORY/verdicts.json`, with a 16-digit hexadecimal
`run_id` and an `episodes` array of 15 objects, each containing `task` and `verdict`. Use the exact
task ID and one of `passed`, `failed` or `invalid`. The operator must check provenance. The exporter
checks structure and run identity. A local agent completion never supplies a benchmark verdict.
Report invalid episodes for review. An invalid episode withholds both aggregate rates.
Keep the original external result privately beside the transcription as an optional regular file
named `verdict-source`. Only its SHA-256 digest appears in the report. Verify the transcription
against the original independently. A missing source leaves a null digest. For retries and invalid
episodes the report leaves `graded_start` null until the organizers identify the graded attempt.

```bash
.venv/bin/python -m benchmark.realtimebench.series "$HOME/realtime-bench" "$HOME/airflow-series.zip"
```

The private archive contains three pass archives and a report with per-task results, mean success,
success on all three attempts, known charges, outstanding reservations and checksums. The individual
pass exporter also accepts a pass directory and a new archive path. Existing files are preserved.

The asynchronous trajectory includes verified page images with rulers, planner image hashes, proposed
lines, rejected lines, action outcomes and instrumented key and click events. Image bounds are relative
to the page. Subtract the crop origin from a picture point to locate it in the saved image. The hash
identifies the planner copy including annotations. The saved base frame omits the history strip.
Bare letters and digits require a single drawing with focus on the page itself. The recorder omits
their values. A final `readback` event ties a later observation to a dispatched step when available.
Its timestamp marks collection at shutdown. A changed screen alone does not establish task success.
Each `condition` event records the local word wait mode, outcome, duration and whether it involved
a numeric comparison. The expected words and matched content stay out of the event log.
HTTP records include model, role, latency, token counts and cost when available. Review missing data,
interruptions and all screenshots locally. Page content may still contain sensitive text. The export
omits raw logs, prompts, typed values, key material and personal settings. It uploads nothing.
