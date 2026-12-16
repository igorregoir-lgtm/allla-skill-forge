#!/usr/bin/env bash
# install.sh — Install Skill-Forge Kit across Antigravity, Claude Code, Codex, Cursor, Grok CLI, and Hermes.
#
# Usage:
#   ./install.sh                  Install symlinks, initialize ~/.skillforge, rebuild index, run doctor
#   ./install.sh --dry-run        Preview actions without modifying files
#   ./install.sh --remove         Remove symlinks created by this kit (user skills untouched)
#   ./install.sh --store <dir>    Link and remember a custom skills store for subsequent sessions
#   ./install.sh --project-rules FILE    Also add automatic review to a project's instruction file
#   ./install.sh --rules-only FILE       Set up review for a native plugin or an existing install
#   ./install.sh --rules-only FILE --remove   Remove only the managed rules from FILE
set -euo pipefail

KIT_ROOT="$(CDPATH="" cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
STORE="${SKILLFORGE_STORE:-$KIT_ROOT/skills}"
DATA_DIR="${SKILLFORGE_DATA:-${PLUGIN_DATA:-$HOME/.skillforge}}"
DRY=0
REMOVE=0
STORE_GIVEN=0
RULES_FILE=""
RULES_ONLY=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --remove) REMOVE=1 ;;
    --project-rules|--rules-only)
      if [ "$#" -lt 2 ] || [ -z "$2" ] || [[ "$2" == -* ]] || [ -n "$RULES_FILE" ]; then
        echo "Specify one project instruction file, e.g. --project-rules ../my-project/AGENTS.md" >&2
        exit 2
      fi
      if [ "$1" = "--rules-only" ]; then RULES_ONLY=1; fi
      RULES_FILE="$2"
      shift
      ;;
    --store)
      if [ "$#" -lt 2 ] || [ -z "$2" ] || [[ "$2" == -* ]]; then
        echo "missing directory argument for --store" >&2
        exit 2
      fi
      STORE="$2"
      STORE_GIVEN=1
      shift
      ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

export SKILLFORGE_ROOT="$KIT_ROOT"
export SKILLFORGE_DATA="$DATA_DIR"
export SKILLFORGE_STORE="$STORE"

if [ "$RULES_ONLY" -eq 1 ] && [ "$STORE_GIVEN" -eq 1 ]; then
  echo "--rules-only does not link a store. Use --project-rules with --store." >&2
  exit 2
fi
if [ "$REMOVE" -eq 1 ] && [ -n "$RULES_FILE" ] && [ "$RULES_ONLY" -eq 0 ]; then
  echo "Use --rules-only FILE --remove to remove project rules separately from skill links." >&2
  exit 2
fi
if [ "$REMOVE" -eq 0 ]; then
  if [[ -L "$DATA_DIR/root" || ( -e "$DATA_DIR/root" && ! -f "$DATA_DIR/root" ) ]]; then
    echo "Cannot record the kit location. Expected a regular file at $DATA_DIR/root." >&2
    exit 2
  fi
fi
STORE_RECORD="$DATA_DIR/active-store.json"
if [ "$RULES_ONLY" -eq 0 ] && [[ -L "$STORE_RECORD" || ( -e "$STORE_RECORD" && ! -f "$STORE_RECORD" ) ]]; then
  echo "Cannot record the active skills store. Expected a regular file at $STORE_RECORD." >&2
  exit 2
fi

if [ -n "$RULES_FILE" ]; then
  set -- "$KIT_ROOT/engine/project_rules.py"
  if [ "$DRY" -eq 1 ]; then set -- "$@" --dry-run; fi
  if [ "$REMOVE" -eq 1 ]; then set -- "$@" --remove; fi
  python3 "$@" "$RULES_FILE"
  if [ "$REMOVE" -eq 1 ]; then exit 0; fi
fi

if [ "$REMOVE" -eq 1 ]; then
  # Without --store, take back the links of every store this machine linked from, wherever they live.
  if [ "$STORE_GIVEN" -eq 0 ]; then
    set -- --store "$KIT_ROOT/skills" --remove --all
  else
    set -- --store "$STORE" --remove
  fi
  if [ "$DRY" -eq 1 ]; then set -- "$@" --dry-run; fi
  python3 "$KIT_ROOT/engine/skills_link.py" "$@"
  if [ "$DRY" -eq 0 ]; then
    if [ "$STORE_GIVEN" -eq 0 ]; then set -- --forget-all; else set -- --forget "$STORE"; fi
    python3 -B "$KIT_ROOT/engine/paths.py" "$@"
  fi
  exit 0
fi

echo "==> Skill-Forge Kit installer"
echo "    kit  : $KIT_ROOT"
echo "    store: $STORE"
echo "    data : $DATA_DIR"

record_kit_root() {
  mkdir -p "$DATA_DIR"
  # Git Bash on Windows names this folder /d/...; native Windows programs read the file too, so it
  # gets the form both understand (D:/...). Without cygpath (macOS, Linux) the path is already native.
  local root_record="$KIT_ROOT"
  if command -v cygpath >/dev/null 2>&1; then root_record="$(cygpath -m "$KIT_ROOT")"; fi
  printf '%s\n' "$root_record" > "$DATA_DIR/root"
}

if [ "$RULES_ONLY" -eq 1 ]; then
  if [ "$DRY" -eq 0 ]; then
    record_kit_root
    echo "Automatic review rules ready. Start a new session in the project to load them."
  fi
  exit 0
fi

if [ "$DRY" -eq 0 ]; then
  mkdir -p "$DATA_DIR/state/proposals"
  if [ ! -f "$DATA_DIR/SKILL-LOG.md" ]; then
    cat > "$DATA_DIR/SKILL-LOG.md" <<'LOGEOF'
# SKILL-LOG

Append-only audit log of skill creations, updates, merges, and retirements.

| Date | Skill | Kind | Reason | Summary |
|---|---|---|---|---|
LOGEOF
  fi
fi

echo
echo "==> Linking skills to detected coding agents"
# A collision does not stop the rest of the install, but the install exits with its code (RF-34).
LINK_STATUS=0
if [ "$DRY" -eq 1 ]; then
  python3 "$KIT_ROOT/engine/skills_link.py" --store "$STORE" --dry-run
else
  python3 "$KIT_ROOT/engine/skills_link.py" --store "$STORE" || LINK_STATUS=$?
fi

echo
echo "==> Rebuilding offline TF-IDF index and running skills doctor"
if [ "$DRY" -eq 0 ]; then
  python3 "$KIT_ROOT/engine/skill_match.py" --store "$STORE" --rebuild
fi
python3 "$KIT_ROOT/engine/skills_doctor.py" --store "$STORE"

if [ "$LINK_STATUS" -ne 0 ]; then
  # A partial first install still gives the linked skills a root. A failed replacement
  # must leave the previous kit and its selected store together.
  # A link the system refused (exit 1) also leaves some skills linked.
  if [ ! -e "$DATA_DIR/root" ]; then record_kit_root; fi
  echo >&2
  if [ "$LINK_STATUS" -eq 2 ]; then
    echo "Install finished, but collisions remain: the skills listed under COLLISIONS were not linked. Move or rename those local copies and run install.sh again." >&2
  else
    echo "Install finished, but some skills could not be linked: see the messages above, fix the cause and run install.sh again." >&2
  fi
  exit "$LINK_STATUS"
fi

echo
if [ "$DRY" -eq 1 ]; then
  echo "Preview only. No installation or project changes were made."
  exit 0
fi
python3 -B "$KIT_ROOT/engine/paths.py" --select "$STORE"
record_kit_root
echo "Done. Kit root persisted at $DATA_DIR/root. Store recorded in $STORE_RECORD."
if [ -n "$RULES_FILE" ]; then
  echo "Automatic review rules ready. Start a new session in the project to load them."
else
  echo "Project instructions unchanged. Enable automatic review once per project:"
  echo "  \"$KIT_ROOT/install.sh\" --rules-only /path/to/project/AGENTS.md"
  echo "Use CLAUDE.md for Claude Code, or copy $KIT_ROOT/rules/AGENTS.md into the instructions your agent loads."
fi
echo "For Antigravity native plugin mode: agy plugin install \"$KIT_ROOT\""
echo "For Claude Code local plugin mode : claude --plugin-dir \"$KIT_ROOT\""
