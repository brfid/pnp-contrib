import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
SPEC = importlib.util.spec_from_file_location("screen_board", TOOLS / "screen-board.py")
screen = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(screen)

MONOTONE = ("Six-by-six table 63 on one active row and one active column needs exactly VALUE "
            "AND/OR gates of fan-in at most two, each reading earlier wires. No NOT.")
ONE_NOT = ("Six-by-six table 63 needs exactly VALUE AND/OR/NOT gates with at most one NOT "
           "and at most two earlier wires per gate on one active row and column")


def row(unit, **fields):
    return {"id": unit, "title": "Ordinary theorem", "kind": "prove", "offerable": True,
            "holders": [], "held": 0, **fields}


def pr(number, title="", branch=""):
    return {"number": number, "title": title, "headRefName": branch, "headRefOid": "a" * 40,
            "url": f"https://example.test/{number}"}


def page(nodes, next_cursor=None, count=None):
    return {"repository": {"pullRequests": {
        "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor},
        "nodes": nodes, "totalCount": len(nodes) if count is None else count}}}


class ScreenTests(unittest.TestCase):
    def test_bulk_prs_and_targeted_paths(self):
        path = f"{screen.OUTSIDE}/V_meta_4__k123.lean"
        github_pages = [page([pr(1, title="L-meta-6 and L-meta-60", branch="L-meta-8")],
                             next_cursor="a", count=2), page([pr(2)], count=2)]
        with patch.object(screen, "graphql", side_effect=github_pages) as graphql:
            prs, errors, notes = screen.open_pull_requests()
        self.assertEqual(([], []), (errors, notes))
        self.assertEqual(2, graphql.call_count)
        self.assertIn('after:"a"', graphql.call_args.args[0])
        rows = screen.board_rows({"gaps": [row("L-meta-6"), row("L-gct-1", pr_numbers=[2])]})
        files = {1: {path: "ADDED"}, 2: {f"{screen.OUTSIDE}/L_meta_8.lean": "DELETED"}}
        with patch.object(screen, "changed_paths", return_value=(files, {})) as changed_paths:
            self.assertEqual([], screen.attach_matching_paths(prs, rows, None))
            self.assertEqual([1, 2], changed_paths.call_args.args[0])
        hits = screen.index_prs(prs, rows)
        self.assertEqual(["path"], hits["L-meta-4"][0]["evidence"])
        self.assertEqual(["title"], hits["L-meta-6"][0]["evidence"])
        self.assertEqual(["title"], hits["L-meta-60"][0]["evidence"])
        self.assertEqual(["head"], hits["L-meta-8"][0]["evidence"])
        self.assertEqual(["desk"], hits["L-gct-1"][0]["evidence"])

    def test_family_shortlist_checks_paths_for_inactive_reverse_pair(self):
        rows = screen.board_rows({"gaps": [
            row("L-meta-1"),
            row("L-lib-2", offerable=False, twin_of="L-meta-1"),
            row("L-lib-3"),
        ]})
        prs = {2: pr(2, branch="L-lib-2"), 3: pr(3, branch="L-lib-3")}
        path = f"{screen.OUTSIDE}/L_lib_2.lean"
        with patch.object(screen, "changed_paths", return_value=({2: {path: "ADDED"}}, {})) as changed_paths:
            self.assertEqual([], screen.attach_matching_paths(prs, rows, "meta"))
        changed_paths.assert_called_once_with([2], expected_heads={2: prs[2]["headRefOid"]})
        [candidate] = screen.assemble(rows, prs, [], {}, {}, "meta")
        self.assertEqual("filing observed", candidate["status"])
        self.assertEqual(["head", "path"], candidate["pairs"][0]["open_prs"][0]["evidence"])

    def test_pagination_error_preserves_partial_positive_evidence(self):
        with patch.object(screen, "graphql", side_effect=[page([pr(1)], next_cursor="a", count=2),
                                                          ValueError("rate limit")]):
            prs, errors, notes = screen.open_pull_requests()
        self.assertEqual([1], list(prs))
        self.assertEqual(["rate limit"], errors)
        self.assertEqual([], notes)

    def test_moving_open_pr_count_is_not_a_failed_page(self):
        with patch.object(screen, "graphql", side_effect=[page([pr(1)], next_cursor="a", count=2),
                                                          page([pr(2)], count=3)]):
            prs, errors, notes = screen.open_pull_requests()
        self.assertEqual([1, 2], list(prs))
        self.assertEqual([], errors)
        self.assertIn("2 seen, 3", notes[0])

    def test_rank_and_pairs(self):
        rows = screen.board_rows({"gaps": [
            row("L-meta-1", title=MONOTONE, kind="value", value_max=10),
            row("L-meta-2", title=ONE_NOT, kind="value", value_max=10),
            row("L-meta-3", title=ONE_NOT, kind="value", value_max=0),
            row("L-lib-1"), row("L-lib-2", offerable=False, twin_of="L-lib-1", reason="twin_primary_open"),
            row("L-lib-3", paired_with="L-lib-4"),
            row("L-lib-4", offerable=False, held=1, holders=[{"handle": "contributor"}]),
            row("L-lib-5", reserved=True), row("L-lib-6", twin_of="L-lib-7"),
            row("L-gct-5", paired_with="L-gct-6"),
            row("L-gct-6", offerable=False, reason="set_aside"),
        ]})
        circuit = {"path": "proof", "definition": "wit", "gates": 1, "not_gates": 1}
        monotone = {"path": "other", "definition": "wit", "gates": 4, "not_gates": 0}
        result = screen.assemble(rows, {}, ["V_lib_2__k7.lean"], {(6, 63): [circuit, monotone]}, {}, None)
        items = {item["unit"]: item for item in result}
        self.assertEqual(["L-meta-2", "L-meta-1"], list(items)[:2])
        self.assertEqual([monotone], items["L-meta-1"]["witnesses"])
        self.assertEqual([circuit, monotone], items["L-meta-2"]["witnesses"])
        self.assertEqual("filing observed", items["L-lib-1"]["status"])
        self.assertEqual("L-lib-2", items["L-lib-1"]["pairs"][0]["unit"])
        self.assertIn("held", items["L-lib-3"]["pairs"][0])
        self.assertNotIn("L-lib-2", items)
        for unit in ("L-lib-3", "L-lib-5"):
            self.assertEqual("holder or desk restriction observed", items[unit]["status"])
        self.assertEqual("candidate", items["L-gct-5"]["status"])
        self.assertEqual("set_aside", items["L-gct-5"]["pairs"][0]["reason"])
        self.assertEqual("inconclusive", items["L-lib-6"]["status"])

    def test_source_failure_makes_absence_inconclusive(self):
        with patch.object(screen, "get_desk", return_value={"gaps": [row("L-meta-1"), row("L-lib-2")],
                                                          "updated_at": "date"}), patch.object(
                screen, "main_tree", side_effect=ValueError("no upstream")), patch.object(
                screen, "open_pull_requests", return_value=({}, ["offline"], [])), patch.object(
                screen, "witness_index", side_effect=ValueError("bad checkout")):
            result = screen.screen(Path("does-not-exist"), "meta", 10)
        self.assertEqual({"main", "open_prs", "witness_index"}, set(result["errors"]))
        self.assertEqual("date", result["board_updated_at"])
        self.assertEqual("inconclusive", result["candidates"][0]["status"])
        self.assertEqual(1, result["offerable"])

    def test_literal_lookup_from_git_objects_and_gate_semantics(self):
        with tempfile.TemporaryDirectory() as work:
            checkout = Path(work)
            git = ["git", "-C", work]
            subprocess.run([*git, "init", "-q"], check=True)
            source = checkout / screen.OUTSIDE / "V_meta_8__k1.lean"
            source.parent.mkdir(parents=True)
            source.write_text("""
private def witness : PEqualNP.CircuitLowerBounds.Circuit :=
  ⟨[⟨.and, [0, 0]⟩], 12⟩
def inverse : Circuit := { gates := [⟨GateOp.not, [0]⟩], output := 12 }
def invalid : Circuit := ⟨[⟨.or, [0, 0, 0]⟩], 12⟩
def forward : Circuit := ⟨[⟨.or, [0, 12]⟩], 12⟩
def unsupported : Circuit := ⟨[⟨.maj, [0]⟩], 12⟩
""")
            subprocess.run([*git, "add", str(source)], check=True)
            subprocess.run([*git, "-c", "user.email=test@example.test", "-c", "user.name=Test",
                            "commit", "-qm", "Test circuits"], check=True)
            source.unlink()
            cache = checkout / "cache.json"
            targets = [{"side": 6, "table": 63}, {"side": 6, "table": (1 << 36) - 1 - 63},
                       {"side": 5, "table": 31}]
            result, commit = screen.witness_index(checkout, targets, cache)
            self.assertTrue(cache.is_file())
            original_run = subprocess.run

            def read_revision_only(args, **kwargs):
                self.assertIn("rev-parse", args)
                return original_run(args, **kwargs)

            with patch.object(screen.subprocess, "run", side_effect=read_revision_only):
                cached, cached_commit = screen.witness_index(checkout, targets, cache)
            self.assertEqual((result, commit), (cached, cached_commit))
            source.write_text("def alternative : Circuit := ⟨[], 0⟩\n")
            subprocess.run([*git, "add", str(source)], check=True)
            subprocess.run([*git, "-c", "user.email=test@example.test", "-c", "user.name=Test",
                            "commit", "-qm", "Change circuits"], check=True)
            updated, new_commit = screen.witness_index(checkout, targets, cache)
            self.assertNotEqual(commit, new_commit)
            self.assertEqual(["alternative"], [item["definition"] for item in updated[(6, 63)]])
        self.assertRegex(commit, r"^[0-9a-f]{40}$")
        self.assertEqual(["witness"], [item["definition"] for item in result[(6, 63)]])
        self.assertEqual([1], [item["not_gates"] for item in result[(6, (1 << 36) - 1 - 63)]])
        self.assertFalse(result[(5, 31)])

    def test_titles_match_only_supported_value_families(self):
        title = "On one active row and one active column, table 913 needs exactly VALUE AND/OR/NOT gates of fan-in at most two"
        self.assertEqual({"side": 5, "table": 913, "model": "and-or-not"},
                         screen.circuit_target(row("L-meta-1", kind="value", title=title)))
        self.assertIsNone(screen.circuit_target(row("L-meta-1", kind="refute", title=title)))
        self.assertIsNone(screen.circuit_target(row("L-meta-1", kind="value", title="table 913 on arbitrary inputs")))
