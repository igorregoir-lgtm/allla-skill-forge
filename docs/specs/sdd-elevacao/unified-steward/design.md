# Local report design

One deterministic pipeline owns the cycle, comparison and archive. Source readers supply observations and platform drivers handle installation, opening and notifications.

```mermaid
flowchart LR
  A[Native history] --> C[Local report]
  B[allla history] --> C
  D[Store and selected projects] --> C
  C --> E[Private HTML and weekly state]
  E --> F[Desktop delivery]
```

## Invariants

1. A reader sees one source per report. It never writes decisions.
2. State belongs to one store and history. The original Mac directory is an explicit migration option.
3. Each completed week stays closed. A failed open retries the saved file.
4. A missing source is distinct from an empty queue. Malformed records are visible.
5. Links come from enumerated local files. Input text never becomes markup or executable code.
6. Store traversal skips links. Discovery grants no permission to run a checker.
7. A failed scan preserves the weekly comparison. Preview and delivery share a file lock.
8. Registration is per user. Existing foreign jobs survive installation and removal.

The native reader verifies the kit ledger. The Markdown reader validates fields and reports partial results without inventing a ledger. No database, account or model is involved. Keep a backup of a recognized original schedule until the first run succeeds.
