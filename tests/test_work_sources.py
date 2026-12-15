"""Only project-scoped evidence may inform a skill proposal."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kit_env import KIT_ROOT

sys.path.insert(0, str(KIT_ROOT / "engine"))
import work_sources  # noqa: E402


class ProjectEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.repo = self.home / "project"
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_invoices.py").write_text("RAW_SOURCE = 'sensitive'", encoding="utf-8")
        (self.repo / "README.md").write_text("# Invoice imports\nA private conversation.", encoding="utf-8")
        self.graph = self.repo / "graphify-out/graph.json"
        self.graph.parent.mkdir()

    def write_graph(self, path, links="links"):
        path.write_text(json.dumps({
            "nodes": [{"id": "x", "label": "Ledger reconciliation", "text": "GRAPH_BODY"},
                      {"id": 1, "label": "Payment batches"}],
            links: [{"source": "x", "target": 1, "relation": "checks"}],
        }), encoding="utf-8")

    def test_graph_and_relations_before_repository_from_nested_directory(self):
        self.write_graph(self.graph)
        with patch.object(Path, "cwd", return_value=self.repo / "tests"):
            rows, warnings = work_sources.inspect_projects([], [])
        self.assertFalse(warnings)
        self.assertEqual({r[0] for r in rows}, {"graph"})
        self.assertTrue(any("Ledger reconciliation" in h and "checks" in h and "Payment batches" in h
                            for _, _, h in rows))
        self.assertNotIn("GRAPH_BODY", str(rows))
        self.assertEqual(rows, work_sources.inspect_projects([str(self.repo)], [])[0])

    def test_edges_and_other_auto_graph_locations(self):
        for rel in ("Knowledge/outputs/graphify/graph.json", "graph.json"):
            path = self.repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            self.write_graph(path, "edges")
            rows, _ = work_sources.inspect_projects([str(self.repo)], [])
            self.assertTrue(any(source == "graph" and "checks" in h for source, _, h in rows))
            path.unlink()

    def test_bad_graph_falls_back_without_emitting_private_paths(self):
        for body in (b"{", b"\xff", b'{"nodes":[]}', b'{"nodes":[{"id":1,"label":"main"}]}',
                     b'{"nodes":[{"id":[],"label":null}]}'):
            self.graph.write_bytes(body)
            rows, warnings = work_sources.inspect_projects([str(self.repo)], [])
            self.assertTrue(warnings)
            self.assertNotIn(str(self.home), str(warnings))
            self.assertEqual({s for s, _, _ in rows}, {"repository"})
            self.assertIn("test_invoices.py", str(rows))
            self.assertIn("Invoice imports", str(rows))
            self.assertNotIn("RAW_SOURCE", str(rows))
            self.assertNotIn("private conversation", str(rows))
        self.write_graph(self.graph)
        with patch.object(work_sources, "MAX_GRAPH_BYTES", 4):
            rows, warnings = work_sources.inspect_projects([str(self.repo)], [])
        self.assertTrue(warnings)
        self.assertIn("test_invoices.py", str(rows))

    def test_explicit_sources_are_scoped_and_stable(self):
        self.write_graph(self.graph)
        other = self.home / "other"
        other.mkdir()
        (other / "test_invoices.py").touch()
        just_graph, _ = work_sources.inspect_projects([], [str(self.graph)])
        self.assertEqual({s for s, _, _ in just_graph}, {"graph"})
        rows, _ = work_sources.inspect_projects([str(self.repo), str(other), str(other)], [str(self.graph)])
        self.assertEqual({s for s, _, _ in rows}, {"graph", "repository"})
        self.assertEqual(sum("test_invoices.py" in h for _, _, h in rows), 2)
        self.assertEqual(len({k for _, k, _ in rows}), len(rows))
        self.assertNotIn(str(self.home), str(rows))

    def test_home_and_unrelated_roots_are_not_implicit_projects(self):
        (self.home / "package.json").touch()
        with patch.object(Path, "home", return_value=self.home), patch.object(Path, "cwd", return_value=self.home):
            self.assertFalse(work_sources.inspect_projects([], [])[0])
            self.assertFalse(work_sources.inspect_projects([str(self.home)], [])[0])

    def test_excluded_names_and_links_are_never_followed(self):
        for name in ("node_modules", "dist", ".hidden", "vendor", "__pycache__"):
            folder = self.repo / name
            folder.mkdir()
            (folder / "private_sentinel.py").touch()
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "private_link_target.py").touch()
        self.write_graph(outside / "private_graph.json")
        (self.repo / "linked").symlink_to(outside, target_is_directory=True)
        self.graph.symlink_to(outside / "private_graph.json")
        rows, _ = work_sources.inspect_projects([str(self.repo)], [])
        self.assertNotIn("private_", str(rows))
        self.assertNotIn("Payment batches", str(rows))
        self.assertFalse(work_sources.inspect_projects([str(self.repo / "linked")], [])[0])
        self.assertFalse(work_sources.inspect_projects([], [str(self.repo / "linked/private_graph.json")])[0])

    def test_bad_graph_fields_cannot_supply_a_hint(self):
        self.graph.write_text(json.dumps({"nodes": [
            {"id": "a", "label": "API_KEY=secret-sentinel"},
            {"id": "b", "label": "Email private@example.test"},
            {"id": "c", "label": "bad\nheading"},
            {"id": "d", "label": "BadPath", "source_file": ".hidden/secret.py"},
            {"id": "e", "label": "Order reconciliation"},
        ]}), encoding="utf-8")
        rows, _ = work_sources.inspect_projects([], [str(self.graph)])
        self.assertEqual([h for _, _, h in rows], ["Order reconciliation"])

    def test_unreadable_explicit_graph_falls_back_only_to_its_own_project(self):
        self.graph.write_text("{", encoding="utf-8")
        unrelated = self.home / "other"
        (unrelated / ".git").mkdir(parents=True)
        (unrelated / "unrelated_module.py").touch()
        with patch.object(Path, "cwd", return_value=unrelated):
            rows, warnings = work_sources.inspect_projects([], [str(self.graph)])
        self.assertTrue(warnings)
        self.assertIn("test_invoices.py", str(rows))
        self.assertNotIn("unrelated_module", str(rows))

    def test_never_open_hidden_or_sensitive_graph_inputs(self):
        for file in (".hidden/graph.json", "keys/credentials.json", "node_modules/graph.json"):
            path = self.home / file
            path.parent.mkdir()
            self.write_graph(path)
            with patch.object(Path, "open", side_effect=AssertionError("graph must not be opened")):
                self.assertFalse(work_sources.inspect_projects([], [str(path)])[0])

    def test_protected_path_is_rejected_before_any_inspection(self):
        for name in work_sources.PROTECTED:
            root = self.home / name / "project"
            with patch.object(Path, "is_symlink", side_effect=AssertionError("path must not be inspected")):
                records, warnings = work_sources.inspect_projects([str(root)], [str(root / "graph.json")])
            self.assertFalse(records)
            self.assertNotIn(str(self.home), str(warnings))

    def test_invalid_graph_outside_a_project_does_not_start_a_directory_scan(self):
        graph = self.home / "graph.json"
        graph.write_text("{", encoding="utf-8")
        with patch.object(work_sources, "_repository_hints", side_effect=AssertionError("unrelated directory")):
            self.assertFalse(work_sources.inspect_projects([], [str(graph)])[0])
            with patch.object(Path, "cwd", return_value=self.home):
                self.assertFalse(work_sources.inspect_projects([], [])[0])
                self.write_graph(graph)
                self.assertTrue(work_sources.inspect_projects([], [])[0])

    def test_missing_explicit_graph_uses_only_its_own_repository(self):
        rows, warnings = work_sources.inspect_projects([], [str(self.graph)])
        self.assertTrue(warnings)
        self.assertIn("test_invoices.py", str(rows))
        self.assertEqual({source for source, _, _ in rows}, {"repository"})

    def test_recognized_codex_worktree_can_use_its_graph(self):
        project = self.home / ".codex/worktrees/123/orders"
        project.mkdir(parents=True)
        graph = project / "graph.json"
        self.write_graph(graph)
        with patch.object(Path, "home", return_value=self.home), patch.object(Path, "cwd", return_value=project):
            self.assertFalse(work_sources.inspect_projects([], [str(graph)])[0])
            (project / ".git").touch()
            for repos, graphs in (([], []), ([str(project)], []), ([], [str(graph)])):
                rows, warnings = work_sources.inspect_projects(repos, graphs)
                self.assertFalse(warnings)
                self.assertIn("Payment batches", str(rows))

    def test_explicit_repository_is_checked_for_sensitive_ancestors(self):
        for name in ("raw", "Secrets", ".private", "vendor", "node_modules"):
            project = self.home / name / "orders"
            project.mkdir(parents=True)
            with patch.object(work_sources, "_repository_hints", side_effect=AssertionError("sensitive project")):
                self.assertFalse(work_sources.inspect_projects([str(project)], [])[0])
        project = self.home / "data" / "orders"
        project.mkdir(parents=True)
        (project / "invoice_import.py").touch()
        self.assertIn("invoice_import.py", str(work_sources.inspect_projects([str(project)], [])[0]))
