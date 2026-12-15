#!/usr/bin/env bash
# install.sh — Install Skill-Forge Kit across Antigravity, Claude Code, Codex, Cursor, Grok CLI, and Hermes.
#
# Usage:
#   ./install.sh                  Install symlinks, initialize ~/.skillforge, rebuild index, run doctor
#   ./install.sh --dry-run        Preview actions without modifying files
#   ./install.sh --remove         Remove symlinks created by this kit (user skills untouched)
#   ./install.sh --store <dir>    Link skills from a custom store directory instead of ./skills
set -euo pipefail

KIT_ROOT="$(CDPATH="" cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
STORE="$KIT_ROOT/skills"
DATA_DIR="${SKILLFORGE_DATA:-$HOME/.skillforge}"
DRY=0
REMOVE=0
STORE_GIVEN=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --remove) REMOVE=1 ;;
    --store)
      if [ "$#" -lt 2 ] || [[ "$2" == -* ]]; then
        echo "missing directory argument for --store" >&2
        exit 2
      fi
      STORE="$2"
      STORE_GIVEN=1
      shift
      ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

export SKILLFORGE_ROOT="$KIT_ROOT"
export SKILLFORGE_DATA="$DATA_DIR"
export SKILLFORGE_STORE="$STORE"

if [ "$REMOVE" -eq 1 ]; then
  # Without --store, take back the links of every store this machine linked from, wherever they live.
  set -- --store "$STORE" --remove
  if [ "$STORE_GIVEN" -eq 0 ]; then set -- "$@" --all; fi
  if [ "$DRY" -eq 1 ]; then set -- "$@" --dry-run; fi
  python3 "$KIT_ROOT/engine/skills_link.py" "$@"
  exit 0
fi

echo "==> Skill-Forge Kit installer"
echo "    kit  : $KIT_ROOT"
echo "    store: $STORE"
echo "    data : $DATA_DIR"

if [ "$DRY" -eq 0 ]; then
  mkdir -p "$DATA_DIR/state/proposals"
  # Git Bash on Windows names this folder /d/...; native Windows programs read the file too, so it
  # gets the form both understand (D:/...). Without cygpath (macOS, Linux) the path is already native.
  ROOT_RECORD="$KIT_ROOT"
  if command -v cygpath >/dev/null 2>&1; then ROOT_RECORD="$(cygpath -m "$KIT_ROOT")"; fi
  printf '%s\n' "$ROOT_RECORD" > "$DATA_DIR/root"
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
  echo >&2
  echo "Install finished, but collisions remain: the skills listed under COLLISIONS were not linked. Move or rename those local copies and run install.sh again." >&2
  exit "$LINK_STATUS"
fi

echo
echo "Done. Kit root persisted at $DATA_DIR/root."
echo "For automatic skill review during tasks, include the contents of $KIT_ROOT/rules/AGENTS.md"
echo "in your agent's project instructions (AGENTS.md, CLAUDE.md or equivalent) unless already loaded."
echo "For Antigravity native plugin mode: agy plugin install \"$KIT_ROOT\""
echo "For Claude Code local plugin mode : claude --plugin-dir \"$KIT_ROOT\""
