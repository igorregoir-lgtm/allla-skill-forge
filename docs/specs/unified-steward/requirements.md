# Weekly reports · acceptance plan

Status: delivered and released as 2.2.0 on 2026-12-15 (commit `52beca9`). Every criterion below is
covered by `tests/test_unified_steward.py` and `tests/test_local_steward.py`.

Review health, changes and open decisions locally from a single scheduled report.
Only the reader decides whether to apply a proposal.

- [x] RF-01 When the chosen store has the allla layout, read its sibling session log and Markdown headers. Otherwise use the native kit history. Allow an explicit source. Never mix counts.
- [x] RF-02 When a report is built, show the source, real usage for two seven-day windows, long skills, pending and approved work, local links, changes and any incomplete coverage. A preview never moves the weekly reference.
- [x] RF-03 When a script is absent, check explicitly selected project roots without executing it. Never run discovered code. Allow a separately trusted allla installation to verify its own projects and shortcuts.
- [x] RF-04 When the reader chooses English or Brazilian Portuguese, render a responsive, printable, self-contained report and localized alerts. Never include prompt or proposal bodies.
- [x] RF-05 When installed on macOS, Windows or Linux desktops, open once per weekly cycle from Monday 09:00, recover on login and retry hourly. Report an error once per day. Removal keeps history and refuses unrelated jobs.
- [x] RF-06 When adopting the original Mac job, check its identity, retain its reports, time zone, logs and comparison algorithm and restore the previous schedule on failed registration. Never repeat an already delivered edition.
- [x] RF-07 If input is absent, corrupt, linked or inconsistent, disclose limited coverage or fail before replacing the last valid reference. Validate the native ledger before showing its queue.

Risco 1- An incompatible digest would report every skill as changed.
Risco 2- An automatic command inferred from a selected store could execute untrusted code.
Risco 3- Two schedules or a failed notification could repeatedly open a completed edition.
Risco 4- A script path or task name containing spaces and shell characters could redirect a job.
Risco 5- Combining queues could associate a decision with the wrong store.
