"""Exit codes shared by the engine's commands, kept in one place."""
from __future__ import annotations

EXIT_OK = 0
EXIT_ERROR = 1  # the command could not run (missing store, unreadable file, damaged state)
EXIT_REFUSED = 2  # the command ran and refused the input by rule
