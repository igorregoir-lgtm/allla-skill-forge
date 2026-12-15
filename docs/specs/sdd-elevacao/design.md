# Skill-Forge elevation: design

Target architecture and the contracts each wave implements. Requirements and invariants are
in `requirements.md`; the task list is in `tasks.md`.

## 1. Containers

```mermaid
flowchart LR
    human["Human maintainer<br/>decides and approves"]
    agent["Coding agent<br/>observes, proposes, prepares"]
    subgraph core["Deterministic core: engine/ (Python, standard library)"]
        router["skill_match<br/>route"]
        learn["session_learning<br/>telemetry, proposals, decisions"]
        stock["stocktake<br/>inventory, verdicts"]
        doctor["skills_doctor<br/>validation"]
        link["skills_link, separar<br/>links, shared log"]
        ledger["ledger (wave 3)<br/>hash-chained events"]
    end
    subgraph edge["Assistive edge: steward-bot/ (TypeScript, LLM)"]
        tools["bot tools<br/>read through the engine"]
        review["PR review<br/>comment or request changes"]
        pr["stocktake PR<br/>needs human approval"]
    end
    store[("skills store")]
    state[("~/.skillforge<br/>state, results, index")]
    gh["GitHub<br/>branch protection, CODEOWNERS"]
    agent -->|hooks, CLI| core
    human -->|"--decide --by"| learn
    core --> store
    core --> state
    learn --> ledger
    tools -->|execFile, allowlist| core
    review --> gh
    pr --> gh
    human -->|approves| gh
```

The edge never writes to the store or to the state directory. It reaches the core only through
`runEngineScript`, which already takes a script allowlist and an argument array.

## 2. Proposal lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending: --propose (title and text required)
    pending --> accepted: --decide --decision accepted
    pending --> rejected: --decide --decision rejected
    accepted --> rejected: --decide --decision rejected (withdrawal)
    accepted --> applied: --applied
    applied --> [*]
    rejected --> [*]
    note right of accepted
        An acceptance can be withdrawn until it is applied.
        A rejection is final: a new proposal brings the idea back.
        Maintainer's decision of 2026-12-14, kept in
        DECISION_TRANSITIONS in session_learning.py.
    end note
```

`applied` is terminal whatever the table says (INV-04). A decision the table does not list
is refused with exit code 2. `decision_reason` always holds the reason of the last decision,
empty when none was given; `history` keeps every decision with its own reason.

## 3. Contracts

There is no database in this repository, so there is no SQL here. The durable contracts are
file records and exit codes.

### 3.1 Exit codes (`engine/exitcodes.py`, exists since wave 0)

| Code | Name | Meaning |
|---|---|---|
| 0 | `EXIT_OK` | The command ran and approved. |
| 1 | `EXIT_ERROR` | The command could not run: missing store, unreadable file, damaged state. |
| 2 | `EXIT_REFUSED` | The command ran and refused the input by rule. |

Wave 0 uses `2` in `save-results`, `--decide` and `--applied`. `skills_doctor.py`,
`separar.py` and `skills_link.py --check` still exit `1` on refusal; moving them is a
breaking change for callers, so it ships with a version bump (task T-23). `argparse` exits
`2` on a usage error, which the migration keeps and documents as a refusal of the input.

### 3.2 Decision record (wave 1)

```python
# engine/session_learning.py, written by cmd_decide
{
    "status": "accepted",            # or "rejected"
    "decided_at": "2026-12-12T10:00:00Z",
    "decided_by": "<name the human gave with --by>",   # required, never defaulted
    "decision_reason": "<10 characters or more>",      # required
    "decided_via": "non-interactive", # "terminal" when stdin is a terminal; a fact, not proof
}
```

Honest limit, to be written in the README: a command line cannot tell a human from an agent
that types a name. `--by` and the reason make the record nominal and auditable; they do not
make it authentic. The gate that an agent cannot pass is a human review enforced by the git
host on the repository that holds the skills (RF-18).

### 3.3 Ledger (wave 3, new file `engine/ledger.py`)

One JSON object per line:

```json
{"v": 1, "seq": 17, "prev_hash": "<64 hex>", "body": {"event": "accepted", "slug": "..."}, "hash": "<64 hex>"}
```

```python
def canon(record: dict) -> bytes:
    """JSON with sorted keys, no spaces, UTF-8. One byte sequence per value, so two
    different records can never produce the same input to the hash."""

def append(ledger: Path, body: dict) -> dict:
    """Under an exclusive file lock: read the tail, check seq, write the line, fsync,
    then rewrite the anchor file atomically. Returns the stored record."""

def verify(ledger: Path) -> list[str]:
    """Recomputes every hash and link and compares the tail with the anchor.
    Returns the problems found; an empty list means the chain is intact."""
```

- `hash = SHA-256(canon({v, seq, prev_hash, body}))`; the first `prev_hash` is 64 zeros.
- The anchor, `<ledger>.anchor.json`, holds `{"count": n, "head_hash": "..."}`. A chain
  alone protects the middle; the anchor is what notices a tail that was cut off.
- An unreadable line is a verification failure, never a skipped line.
- Declared level: tamper-evident against accidents, truncation and careless edits. It does
  not resist someone who controls the directory, and the README says so.

The proposal files become a projection of the ledger, and `SKILL-LOG.md` is checked against it.

As built (2026-12-15): the ledger is `state/ledger.jsonl`; created and adopted events carry the
proposal's projected state, with the text kept as its SHA-256; `--decide` and `--applied` replay
the ledger and refuse a file that differs from it. Proposals that predate the ledger are adopted
once, when the first write starts it.

### 3.4 Bot tools (wave 1)

| Tool | Contract change |
|---|---|
| `run_skills_doctor` | Returns `state: "ok" \| "failed" \| "no_data"` instead of a boolean. No summary line or zero skills is `no_data`. In a pull request session it reads the changed skills from the git tree of the head commit: only the text of each `SKILL.md` is downloaded, every other file becomes an empty one, and what cannot be checked (symlink, cut tree, unsafe path) makes the answer `no_data`. |
| `submit_skill_pr_review` | Verdicts are `request_changes` and `comment`. Needs a doctor run on the current head, sends that `commit_id`, opens with a doctor line the model does not write, refuses `comment` when doctor failed, and, on a new head that doctor passes, withdraws the bot's own change requests that doctor had caused. A request made for another reason waits for a person. |
| `open_stocktake_pr` | Refuses unless `owner/repo` equals `SKILLFORGE_GITHUB_REPO`. Resets a leftover branch only when nothing but the weekly report changed in it. |
| `post_slack_digest` | Has no channel input: it posts to `SKILLFORGE_SLACK_CHANNEL` or not at all, and never from a pull request session. `threadTs` must match `^\d+\.\d+$`. |
| `run_stocktake_audit` | `changedCount` compares content hashes with the last weekly report kept in the host KV; `null` means there is none. Skills without a person's verdict are listed apart, in `awaitingVerdict`. |
| All tools in a GitHub session | `post_slack_digest`, `list_pending_proposals` and `run_stocktake_audit` refuse: text there comes from strangers and answers are public. |
| GitHub channel | Dispatches a comment only when `author_association` is `OWNER`, `MEMBER` or `COLLABORATOR`, read from the event or, if absent, from the API. No answer means no. |
| `resolveDataDir` | Defaults to the directory the engine writes (`~/.skillforge`), not to a private `.state`. |

### 3.5 CI (wave 2, `.github/workflows/ci.yml`)

```yaml
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v4
      - run: python3 -m unittest discover -s tests
      - run: python3 engine/skills_doctor.py --store skills --no-globals
      - run: cd steward-bot && npm ci --ignore-scripts && npm run check
      - run: cd steward-bot && node --test tests/
```

The runner is pinned by version, because a moving alias changes the machine without a commit.
`npm ci` needs the lockfile committed, so `steward-bot/package-lock.json` leaves `.gitignore`.

### 3.6 TypeScript tests without a new dependency (wave 2)

`node:test` ships with Node, and Node 22.18 or newer loads `.ts` files directly. The pure
functions of `steward-bot/bot/lib/engine.ts` are testable as they are:

```ts
// steward-bot/tests/engine.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { isoWeekKey, resolveResultsPath } from "../bot/lib/engine.ts";

test("a path outside the allowed roots is refused", () => {
  assert.throws(() => resolveResultsPath("/etc/passwd"), /outside allowed/);
});
test("ISO week at a year boundary", () => {
  assert.equal(isoWeekKey(new Date(Date.UTC(2024, 11, 30))), "2025-W01");
});
```

Cases the suite must hold: a sibling folder whose name starts like an allowed root is refused;
a symlink that leaves the root is refused; week 53 and a Sunday resolve to the right week.

## 4. Patterns brought from sibling projects

Each pattern below was read in a working implementation before it was written here, and is
restated in generic terms because this repository is public.

| Pattern | What it does there | Where it lands here |
|---|---|---|
| Walk the working tree in order | Stages committed lines plus the session's lines; history must survive as a subsequence | `engine/separar.py` (done) |
| Reason required to accept | Refuses `accepted` without who said it and when | `cmd_decide` (wave 1) |
| Chain plus tail anchor | Detects a cut tail, an ambiguous hash and an unreadable line | `engine/ledger.py` (wave 3) |
| Single-source guard test | Fails when a canonical list or limit is copied into a second file | `tests/test_parity.py` (wave 2); the line limit already has one |
| Warning, not OK, when nothing was inspected | A check that looked at zero items never prints a pass | `skills_doctor.py` (done), bot tri-state (wave 1) |
| Hook that swallows its own failure | Telemetry never breaks the session it observes | `_run_hook` (done) |
| Lean CI with a short timeout | Read-only permissions, five-minute limit, `npm ci --ignore-scripts` | `.github/workflows/ci.yml` (wave 2) |
