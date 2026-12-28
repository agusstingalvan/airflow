# Realtime-Bench desktop adapter

Use the [official launcher](https://github.com/RealtimeAgents/Realtime-Bench/blob/c41933e3b2ff5709f5099338a71ccee0e55358fd/examples/desktop_agents/launch.py) unchanged. The adapter checks its fixed suffix and applies the English negation guard to the complete variable instruction, including any game guide. A changed template or an ambiguous task stops the launcher. The full original message goes to the configured cloud planner through the automatic task session. This path bypasses spoken command routing and uses the deny policy for confirmation risks.

Activate the checkout's virtual environment and export the absolute checkout root as PYTHONPATH
before starting the launcher. Point its --agent option at airflow.toml here. Use an isolated macOS
test account, Google Chrome, the official HTTPS site and an already configured planner. Window
content sent to the planner can include browser controls and their labels.

Keep the original document in front in a single-page window. A split view stops the task.
Airflow checks the document on reads, before each planner turn and before dispatch. Use numbered
web controls in that document. Keys, steering, aiming, placement and directional scrolling require
focus inside the original page. Request each key or scroll separately so Airflow can check focus
again. These checks and the action restrictions do not isolate the browser or operating system.

The launcher stores the prompt and output per task. Action output includes a Unix timestamp, status and verb. The final summary may be absent when the launcher terminates the task. The adapter does not save screenshots. Confirm the required evidence with the organizers before collecting official runs.

Offline regression checks use a fake reader, a scripted planner and an inert executor.

```bash
.venv/bin/python -m pytest -q tests/benchmarks/test_desktop.py tests/benchmarks/test_tab.py tests/wordwait/test_events.py tests/wordwait/test_duplicates.py
```
