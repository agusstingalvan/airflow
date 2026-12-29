# Realtime-Bench 1.5 desktop evidence

Use a clean, pinned checkout with its existing Python 3.12 or 3.13 environment. Keep the three
runs in a private folder outside the checkout. Use one dedicated macOS account with no personal
data, one Google Chrome guest window at 100% zoom, no split view and no other tabs. Give the
terminal Accessibility, Screen Recording and Input Monitoring. Keep Chrome and macOS unchanged.

## One USD 15 budget for the entire series

Create one dedicated [OpenRouter inference key](https://openrouter.ai/settings/keys) with a USD 15
credit limit and **no reset**. Use OpenRouter credits without external provider keys (BYOK).
Save it in Airflow under Settings > Providers in the dedicated Mac account. Unset
`OPENROUTER_API_KEY`. Keep this key and its limit unchanged for all three passes and retries.
Do not share it with another process. Each charge draws on the same provider limit, including
judge calls and charges for interrupted tasks. Lower Airflow limits still apply.

Preflight, each launch and each task check [the key](https://openrouter.ai/api/v1/key) before
inference. The shared balance comes from OpenRouter, so restarting the launcher cannot reset it.
The private `budget.sha256` binds the original key locally and stays out of exports. Unverifiable
limits, another key, periodic resets, a cap over USD 15 or USD 0.50 or less remaining block a new
task. Within a task OpenRouter enforces the limit. A payment refusal stops the agent. Provider
accounting may lag pending requests. Inspect the remaining key allowance between runs with
`.venv/bin/python -m benchmark.realtimebench.budget "$HOME/realtime-bench"`.

## Prepare once

Use Airflow's saved OpenRouter account, Act mode, the default judge model and pictures on every
turn. The desktop process pins DeepSeek V4.1 Flash 1214 Nitro for planning, pictures, watches
and any cloud judge requests. It disables adaptive routing, model upgrades and backup accounts.
Your saved model preferences and spending limits stay intact. Remove shell overrides for the
brain, model, look model and strictness. Keep the same zoom, window size and display across runs.

Use a fresh directory for this series. Earlier freezes with other models are incompatible.
Keep the previous files for reference and use the new checkout for all three runs.

Save the [official launcher](https://github.com/RealtimeAgents/Realtime-Bench/blob/c41933e3b2ff5709f5099338a71ccee0e55358fd/examples/desktop_agents/launch.py)
unchanged as `~/realtime-bench/launch.py`. Open the [setup page](https://realtimeagents.org/test/)
before creating a run. From the checkout, run the following commands and return to Chrome during
the eight-second countdown.

```bash
.venv/bin/python -m pytest -q tests/benchmarks/test_{budget,flash,evidence,desktop,tab}.py
.venv/bin/python -m benchmark.realtimebench.prepare "$HOME/realtime-bench"
```

Preflight verifies the launcher, checkout, local policy, permissions and account availability.
It captures one verified setup page, tests the asynchronous crop and write, discards that image
and creates `freeze.json` once. It posts no input and makes no model call. It cannot verify account funding,
the remote model endpoint, or the live task verdict. The resolution is Chrome window width and
height in points and the capture scale. Browser zoom remains a manual check.

## Run only when ready

Create a new run for Airflow on the site, share only the test tab, and follow the site's steps
up to the first task. Use the following command once per pass. Paste only the private run URL,
including its watch key, at the hidden prompt. Return to the test tab during the countdown.
The URL can appear in local process arguments while the launcher runs. Never share that URL.

```bash
.venv/bin/python -m benchmark.realtimebench.launch "$HOME/realtime-bench"
```

The launcher starts a fresh process for each task. It can interrupt the process at task end.
Airflow verifies the checkout and settings before each episode and checks the window resolution
on each available picture. It verifies the fixed prompt suffix and checks the whole variable
instruction including game rules. It passes the full original instruction to the English cloud
planner. The planner can receive browser controls and their labels. The session checks the
original tab before planning and acting. Keys and directional motion require page focus.
Confirmation risks are denied. These checks do not isolate the operating system. Model calls
can incur charges. Leave the mouse and keyboard alone. Ctrl+C in the terminal stops the launcher.

Keep all three consecutive full passes and all failures. Record the run IDs without watch keys
and save the site's official verdicts. Report invalid episodes to the organizers.

## Export one complete pass

Use the exact pass directory printed by the launcher under `~/realtime-bench/runs`. Choose a
different output file for each pass. An existing archive will never be replaced.

```bash
.venv/bin/python -m benchmark.realtimebench.export "$HOME/realtime-bench/runs/PASS_DIRECTORY" "$HOME/realtime-bench/pass-1.zip"
```

Each archive contains a freeze, a manifest with SHA-256 checksums and one directory per task
or retry. The trajectory is JSON Lines. Turn records link to verified planner screenshots cropped
to the visible page or game surface. The images retain the planner's rulers. Action records hold
the turn, step, Unix completion time in seconds, duration in milliseconds, verb, status, model
when available, control IDs, safe key names and coordinates. Bounds use page-relative points.
For a point in the pictured element subtract the crop's left and top offsets to locate the pixel.
Actions in the same turn share an image. The trace covers executor commands, not every native
key event inside a motion or internal waits. The site records its own video, events and verdicts.

The writer never waits for disk during a turn. A full queue is counted, and export rejects lost
events, unreadable frames, mixed freezes and missing tasks. Missing observations, interruptions
and empty activity require review. Keep the originals even if export fails. Raw prompts, output
logs, typed strings and settings files stay out of the archive. **Inspect the screenshots before
sharing** because the page itself can show sensitive text. Nothing is uploaded by the exporter.
