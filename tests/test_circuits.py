import importlib.util
import itertools
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools" / "circuits"
SPEC = importlib.util.spec_from_file_location("lean_candidates", TOOLS / "lean_candidates.py")
CIRCUITS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CIRCUITS)


class CircuitGenerationTests(unittest.TestCase):
    witness = {"status": "witness", "rows": 3, "cols": 3, "table": 510,
               "gate_budget": 2, "not_budget": 1, "gates": [["&", 0, 3], ["!", 6]],
               "output": 7}

    def test_replay_checks_reads_back_and_budgets(self):
        CIRCUITS.validate_witness(self.witness)
        for change in ({"not_budget": 0}, {"gate_budget": 1}, {"output": 6},
                       {"gates": [["&", 0, 6], ["!", 6]]}, {"table": 512},
                       {"output": True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                CIRCUITS.validate_witness(self.witness | change)

    def test_upper_statement(self):
        candidate = CIRCUITS.lean_upper(self.witness, "Demo")
        self.assertIn("namespace PEqualNP.Outside.Demo", candidate)
        self.assertIn("end PEqualNP.Outside.Demo\n", candidate)
        self.assertIn("\ntheorem PEqualNP.Outside.Demo :", candidate)
        self.assertIn("ReadsBack 6", candidate)
        self.assertIn("notCount C ≤ 1", candidate)
        self.assertIn("Nat.testBit 510 (3 * i.val + j.val)", candidate)
        self.assertIn("⟨[⟨.and, [0, 3]⟩, ⟨.not, [6]⟩], 7⟩", candidate)
        with self.assertRaises(ValueError):
            CIRCUITS.lean_upper(self.witness, "Demo\naxiom fake")

    def test_pair_encoding(self):
        data = CIRCUITS.pair_data(2, 3, 25)
        count = len(data["pairs"])
        self.assertEqual(count, 9)
        self.assertEqual(data["goal"], 511)
        for index, (p, n) in enumerate(data["pairs"]):
            for offset, (row, col) in ((index, p), (index + count, n)):
                actual = [wire for wire, word in enumerate(data["input_words"]) if word >> offset & 1]
                self.assertEqual(actual, [row, 2 + col])
            self.assertTrue(25 >> (3 * p[0] + p[1]) & 1)
            self.assertFalse(25 >> (3 * n[0] + n[1]) & 1)

    def test_donor_rejects_wrong_revision(self):
        with self.assertRaisesRegex(ValueError, "pinned revision"):
            CIRCUITS.donor_lower(b"import PEqualNP.Defs", 5, 5, 16385, 1, "Demo")

    def test_lean_word_uses_64_bit_limbs(self):
        self.assertEqual(CIRCUITS.lean_word((5 << 64) | 3),
                         "Nat.lor (Nat.shiftLeft (0x5) 64) 0x3")

    def test_root_batches_prove_coverage_and_checks(self):
        result = CIRCUITS.splice_root_checks("-- INSERT ROOT CHECKS\n", 3, [[1], [2], [3]], 2)
        self.assertIn("rootBatch_0 : List (List ℕ) := [[0x1], [0x2]]", result)
        self.assertIn("ROOTS = (rootBatch_0 ++ rootBatch_1)", result)
        self.assertIn("!nopt 3 l", result)
        with self.assertRaises(ValueError):
            CIRCUITS.splice_root_checks("-- INSERT ROOT CHECKS\n" * 2, 3, [], 1)


@unittest.skipUnless(shutil.which("c++"), "C++20 compiler required")
class NativeSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.binary = Path(scratch.name) / "search"
        subprocess.run(["c++", "-std=c++20", "-O2", str(TOOLS / "search.cpp"), "-o", cls.binary],
                       check=True, capture_output=True)

    def run_search(self, rows, cols, table, budget, nots):
        result = subprocess.check_output([self.binary, *map(str, (rows, cols, table, budget, nots))])
        return json.loads(result)

    def test_small_tables_against_direct_enumeration(self):
        # Allow dead wires, repeated operands, and constant intermediates in the oracle.
        def oracle(wires, gates, nots):
            results = set(wires)
            if gates:
                successors = {a & b for a in wires for b in wires} | {a | b for a in wires for b in wires}
                for word in successors - set(wires):
                    results |= oracle(wires + (word,), gates - 1, nots)
                if nots:
                    for word in {15 ^ a for a in wires} - set(wires):
                        results |= oracle(wires + (word,), gates - 1, nots - 1)
            return results

        for budget, nots in itertools.product(range(4), range(2)):
            if nots > budget:
                continue
            expected = oracle(tuple(CIRCUITS.input_words(2, 2)), budget, nots)
            for table in range(1, 15):
                with self.subTest(table=table, budget=budget, nots=nots):
                    result = self.run_search(2, 2, table, budget, nots)
                    if table in expected:
                        CIRCUITS.validate_witness(result)
                    else:
                        self.assertEqual(result["status"], "exhausted")
                        self.assertEqual(result["viable_roots"], result["roots_tried"])

    def test_not_budget(self):
        result = self.run_search(3, 3, 510, 2, 0)
        self.assertEqual(result["status"], "exhausted")
        result = self.run_search(3, 3, 510, 2, 1)
        CIRCUITS.validate_witness(result)
        self.assertEqual(sum(gate[0] == "!" for gate in result["gates"]), 1)

    def test_rejects_invalid_arguments(self):
        for args in ([], ["2", "2", "16", "2", "1"], ["2", "2", "9", "1", "2"]):
            result = subprocess.run([self.binary, *args], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)


LANE_SPEC = importlib.util.spec_from_file_location("lane_certificate", TOOLS / "lane_certificate.py")
LANES = importlib.util.module_from_spec(LANE_SPEC)
LANE_SPEC.loader.exec_module(LANES)


class LaneCertificateTests(unittest.TestCase):
    def test_rectangles_are_nonconstant_proper_subgrids(self):
        rects = list(LANES.rectangles(26988014))
        self.assertTrue(rects)
        for mask, rows, cols, sub in rects:
            self.assertEqual(LANES.popcount(mask), rows * cols)
            self.assertTrue(0 < sub < (1 << (rows * cols)) - 1)
            self.assertNotEqual(mask, LANES.CELL_FULL)

    def test_plan_orders_nodes_and_lanes(self):
        a = LANES.rect_mask((0, 1), (0, 1, 2))
        b = LANES.rect_mask((0, 1, 2), (0, 1, 2))
        c = LANES.rect_mask((0, 1, 2), (0, 1, 2, 3))
        nodes = LANES.plan(0, 12, {str(a): 5, str(b): 5, str(c): 8})
        self.assertEqual([n[0] for n in nodes], [a, c, LANES.CELL_FULL])
        self.assertEqual(nodes[1], (c, 7, [(a, 5)]))
        self.assertEqual(nodes[2], (LANES.CELL_FULL, 11, [(c, 8)]))
        with self.assertRaises(ValueError):
            LANES.plan(0, 12, {str(a): 12})

    def test_packed_fields(self):
        lanes = [(0b11, 5), (0b1100, 6)]
        self.assertEqual(LANES.packed_guard(2), 32 + 32 * 64)
        self.assertEqual(LANES.packed_binit(11, lanes), 38 + 37 * 64)
        self.assertEqual(LANES.pack_flat(0b0011, lanes, False), 64)
        self.assertEqual(LANES.pack_flat(0b0011, lanes, True), 1)

    def test_generate_rejects_wrong_donor_and_value(self):
        with self.assertRaisesRegex(ValueError, "pinned revision"):
            LANES.generate(b"import PEqualNP.Defs", 1, 5, 12, {}, {})


if __name__ == "__main__":
    unittest.main()
