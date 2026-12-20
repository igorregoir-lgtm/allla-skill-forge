"""Optional Hermes adapter. Link this directory into the profile's plugins directory."""
# ruff: noqa: N999 -- Hermes loads plugins by their manifest's directory name.
import json
import re
import subprocess
import sys
from pathlib import Path

# Follow the plugin link back to the kit. Never execute a project-supplied script.
_ENGINE = Path(__file__).resolve().parents[3] / "engine" / "session_learning.py"
_SKILL_FILE = re.compile(r"(?:^|/)skills/(?:skill-forge/)?([^/]+)/SKILL\.md\Z")


def _transform(tool_name, args, result, *, status="", session_id="", turn_id="", **kwargs):
    """Only a successful skill load is evidence of use. Never infer a review."""
    if (tool_name not in ("skill_view", "read_file") or status != "ok"
            or not session_id or not turn_id or not isinstance(args, dict)):
        return None
    try:
        data = json.loads(result)
        if not isinstance(data, dict) or data.get("error") or data.get("success") is False:
            return None
        if tool_name == "skill_view":
            if args.get("file_path") or data.get("success") is not True:
                return None
            skill, via = data.get("name"), "invoke"
        else:
            match = _SKILL_FILE.search(str(args.get("path", "")).replace("\\", "/"))
            if not match or not data.get("content") or data.get("is_binary"):
                return None
            skill, via = match.group(1), "read"
        if not isinstance(skill, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", skill):
            return None

        event = {"session_id": session_id, "turn_id": turn_id, "skill": skill, "via": via}
        response = subprocess.run(
            [sys.executable or "python3", "-I", "-X", "utf8", str(_ENGINE), "--hermes-tool"],
            input=json.dumps(event), capture_output=True, encoding="utf-8", timeout=5, check=False,
        )
        if response.returncode == 0:
            notice = json.loads(response.stdout).get("additional_context")
            if isinstance(notice, str) and notice:
                data["skill_forge"] = notice
                return json.dumps(data, ensure_ascii=False)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        pass
    # Hermes interprets None as "preserve the original tool result".
    return None


def _reminder(**kwargs):
    return {"context": (
        "Skill-Forge project workflow. If you use a skill, check it against the project and actual results. "
        "Before answering, use the terminal to record the assessment for EACH skill. "
        "The skill_forge field in the tool result gives the task ID and exact command. "
        "Use that complete command, including its root lookup, for every step. Each terminal can start "
        "without SF_ROOT. If the path resolves to /engine/session_learning.py, retry using the full "
        "command in skill_forge. If skill_forge or test_suggestion "
        "reports a pending functional test, read --receipt SLUG --json before presenting it. "
        "If the application is queued or running, leave authorship and registration to the kit. "
        "If a receipt says needs_test_case=true and you have permission to write a case, finish preparing it "
        "in this same task. Write case.py outside the skills store. Define check(document, module) "
        "using synthetic inputs and expected results. For each required function, first check "
        "callable(getattr(module, 'function_name', None)) with the real name. Return False for "
        "missing functions, None or wrong results and True on success. Never execute the case on the host. Run "
        'python3 "${SKILLFORGE_ROOT:-$(cat "${SKILLFORGE_DATA:-$HOME/.skillforge}/root")}'
        '/engine/session_learning.py" --prepare-test SLUG --case-from '
        '"/absolute/path/case.py" --json with the actual paths and ID. Add --test-script scripts/name.py '
        "only for a bundled Python module. Use the existing filename relative to the skill, starting "
        "at scripts/ with no directory prefix. On a path error correct the argument and retry now "
        "without renaming files. After acceptance the engine runs it in local Docker. "
        "Verify the receipt without asking again. Show any pending test separately in your final "
        "reply with the full proposal ID, what it checks, why it helps and the recommendation. "
        "A no_change review leaves the test proposal pending until the person decides. "
        "If the instructions are sufficient, use --reviewed with a concrete reason. "
        "Test useful edits on a disposable copy with a concrete case. Use --propose --task with "
        "--instruction or --change-from and report the result with --tested. For measurable effects attach "
        "--acceptance-from or --acceptance-python. If preparation fails, "
        "use --suggestion-only and explain why. Only a person can approve. Keep the live skill "
        "unchanged until approval. The engine applies prepared edits on acceptance. Verify with "
        "--receipt SLUG --json or read the receipt returned by the decision. Only functional_verified=true "
        "confirms functional tests passed on installation. Check effect_verified separately for the specific case. "
        "State missing tests or errors. "
        "Never run a proposed command. One approval covers the test, both negative controls, "
        "registration and a rerun. "
        "For older kits run --show and --verify-chain separately. "
        "For an accepted suggestion without an attached edit, follow "
        "skill-creator in the same task. If recording fails, say so."
    )}


def register(ctx):
    ctx.register_hook("pre_llm_call", _reminder)
    ctx.register_hook("transform_tool_result", _transform)
