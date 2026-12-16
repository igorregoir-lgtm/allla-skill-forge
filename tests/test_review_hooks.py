"""A task stays local to a turn, even for identical requests and concurrent skill calls."""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from kit_env import KIT_ROOT, KitEnvCase

sys.path.insert(0, str(KIT_ROOT / "engine"))
import review_hooks as hooks


class ReviewHooks(KitEnvCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(hooks.paths, "state_dir", return_value=self.data)
        patch.start()
        self.addCleanup(patch.stop)

    def test_begin_replaces_only_the_current_turn_and_end_forgets_it(self):
        key = ("claude-code", "../../private-session")
        first = hooks.begin(*key)
        self.assertRegex(first, r"^[a-f0-9]{32}$")
        self.assertEqual(hooks.current(*key), first)
        files = [p for p in self.data.rglob("*") if p.is_file() and p.stat().st_size]
        self.assertEqual(len(files), 1)
        self.assertNotIn("private-session", str(files[0]))
        self.assertEqual(files[0].read_text().strip(), first)
        other_client = hooks.current("antigravity", key[1])
        second = hooks.begin(*key)
        self.assertEqual(hooks.current(*key), second)
        self.assertEqual(len({first, second, other_client, hooks.current(key[0], "other")}), 4)
        hooks.end(*key)
        hooks.end(*key)
        self.assertFalse(files[0].exists())
        self.assertNotEqual(hooks.current(*key), second)
        self.assertEqual(hooks.current("antigravity", key[1]), other_client)

    def test_missing_session_cannot_pool_unrelated_tasks(self):
        self.assertNotEqual(hooks.current("claude-code", ""), hooks.current("claude-code", ""))
        self.assertFalse(list(self.data.iterdir()))

    def test_damaged_pointer_cannot_inject_instructions_into_a_notice(self):
        task = hooks.current("claude-code", "s")
        pointer = next(p for p in self.data.rglob("*") if p.is_file() and p.stat().st_size)
        pointer.write_bytes(b"bad\ncommands\xff")
        replacement = hooks.current("claude-code", "s")
        self.assertRegex(replacement, r"^[a-f0-9]{32}$")
        self.assertNotEqual(replacement, task)
        self.assertEqual(replacement, hooks.current("claude-code", "s"))

    def test_parallel_first_calls_get_one_task(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            tasks = list(pool.map(lambda _: hooks.current("antigravity", "conversation"), range(8)))
        self.assertEqual(len(set(tasks)), 1)

    def test_cursor_correlates_by_turn_across_tools_and_ignores_file_contents(self):
        payload = {"tool_name": "Read", "conversation_id": "session", "generation_id": "turn",
                   "tool_input": {"file_path": r"C:\demo\.cursor\skills\weekly\SKILL.md"},
                   "tool_output": "untrusted content"}
        session, task, skill, via = hooks.external("cursor", payload)
        self.assertEqual((session, skill, via), ("session", "weekly", "read"))
        self.assertRegex(task, r"^[a-f0-9]{32}$")
        invoke = dict(payload, tool_name="Skill", tool_input={"skill": "team:check"})
        self.assertEqual(hooks.external("cursor", invoke), ("session", task, "check", "invoke"))
        self.assertEqual(hooks.external("cursor", dict(payload, tool_input={"path": "skills/weekly/SKILL.md"})),
                         (session, task, skill, via))
        for changed in ({"generation_id": "next"}, {"conversation_id": "other"}):
            self.assertNotEqual(hooks.external("cursor", dict(payload, **changed))[1], task)
        self.assertFalse(list(self.data.iterdir()))

    def test_hermes_ids_are_namespaced_and_turns_can_be_long(self):
        turn = "session:" + "t" * 72 + ":a2a41bb2"
        payload = {"session_id": "session", "turn_id": turn, "skill": "weekly", "via": "invoke"}
        session, task, skill, via = hooks.external("hermes", payload)
        self.assertEqual((session, skill, via), ("session", "weekly", "invoke"))
        self.assertEqual(hooks.external("hermes", dict(payload, via="read")), (session, task, skill, "read"))
        cursor = {"tool_name": "Skill", "conversation_id": session, "generation_id": turn, "tool_input": {"name": skill}}
        self.assertNotEqual(hooks.external("cursor", cursor)[1], task)
        self.assertFalse(list(self.data.iterdir()))

    def test_bad_events_do_not_leak_untrusted_names_or_create_phantom_uses(self):
        cursor = {"tool_name": "Read", "conversation_id": "session", "generation_id": "turn",
                  "tool_input": {"file_path": "/skills/weekly/SKILL.md"}}
        for fields in ({"tool_name": "Write"}, {"tool_input": []}, {"generation_id": ""}, {"conversation_id": {}},
                       {"tool_input": {"file_path": "not-skills/weekly/SKILL.md"}},
                       {"tool_input": {"file_path": "skills/bad\nname/SKILL.md"}},
                       {"tool_input": {"file_path": "skills/weekly/SKILL.md.bak"}},
                       {"tool_input": {"file_path": "skills/weekly/SKILL.md\n"}},
                       {"tool_name": "Skill", "tool_input": {"name": "x" * 65}}):
            self.assertIsNone(hooks.external("cursor", dict(cursor, **fields)))
        hermes = {"skill": "weekly", "session_id": "session", "turn_id": "turn", "via": "invoke"}
        for fields in ({"skill": ["weekly"]}, {"skill": "bad`name"}, {"via": "edit"}, {"turn_id": None}):
            self.assertIsNone(hooks.external("hermes", dict(hermes, **fields)))
        self.assertIsNone(hooks.external("other", hermes))
        self.assertFalse(list(self.data.iterdir()))
