"""Exercise the wrapper CLI with controlled upstream process outcomes."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "check-proof.py"
OUTSIDE = Path("lean/PEqualNP/Outside")


@unittest.skipUnless(shutil.which("node"), "node is required")
class CheckProof(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.row = self.root / "public-row.json"
        self.row.write_text(json.dumps({"gaps": [{"id": "L-meta-42", "statement": "True"}]}))
        (self.root / OUTSIDE).mkdir(parents=True)
        self.write_script(".github/scripts/outside-guard.mjs", """
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
const [mode, ...args] = process.argv.slice(2);
if (mode === 'gap') {
  if ((args[4] ?? '') !== (process.env.STUB_KIND === 'reduce' ? 'reduce' : '')) process.exit(9);
  writeFileSync(join(args[3], process.env.STUB_KIND_FILE), process.env.STUB_KIND);
  writeFileSync(join(args[3], 'statement.txt'), 'True');
  writeFileSync(join(args[3], 'imports.json'), '[]');
}
if (mode !== process.env.STUB_MISSING_GUARD) console.log('GUARD OK: ' + mode);
""")
        self.write_script("tools/check-lean.mjs", """
import { readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
const [source, statement, kind] = process.argv.slice(2);
const module = 'PEqualNP.Outside.' + source.split('/').at(-1).slice(0, -5);
if (readFileSync(statement, 'utf8') !== 'True' || kind !== process.env.STUB_KIND) process.exit(9);
if (process.env.STUB_CHECKER === 'silent') process.exit(0);
if (process.env.STUB_CHECKER === 'reject') {
  console.log('REJECTED (statement): mismatch');
  process.exit(1);
}
const sha256 = createHash('sha256').update(readFileSync(source)).digest('hex');
const rests_on = process.env.STUB_CHECKER === 'wrong-manifest' ? [] : [{ module, sha256 }];
console.log('MANIFEST ' + JSON.stringify({ rests_on }));
console.log(`ACCEPTED (${kind}): ${module}; fixture accepted`);
if (process.env.STUB_CHECKER === 'changed') writeFileSync(source, 'different');
""")

    def write_script(self, path, source):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source)

    def check(self, *, name="V_meta_42__k3.lean", kind="check", checker="", guard="", kind_file="checker.kind"):
        relative = OUTSIDE / name
        data = b"-- a fixture\n"
        (self.root / relative).write_bytes(data)
        result = subprocess.run(
            [sys.executable, SCRIPT, "L-meta-42", relative, "--proofs", self.root, "--row", self.row],
            env={**os.environ, "STUB_KIND": kind, "STUB_CHECKER": checker,
                 "STUB_MISSING_GUARD": guard, "STUB_KIND_FILE": kind_file},
            capture_output=True,
            text=True,
            check=False,
        )
        return result, hashlib.sha256(data).hexdigest()

    def test_accept_value_refutation_and_reduction(self):
        for name, kind in [
            ("V_meta_42__k3.lean", "check"),
            ("L_meta_42.lean", "refute"),
            ("R_meta_42_2.lean", "reduce"),
        ]:
            with self.subTest(kind=kind):
                result, digest = self.check(name=name, kind=kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("saved public row", result.stdout)
                self.assertIn(f"LOCAL ACCEPTED L-meta-42 SHA-256 {digest}", result.stdout)

    def test_earlier_gap_kind(self):
        result, digest = self.check(kind="refute", name="L_meta_42.lean", kind_file="gap.kind")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"LOCAL ACCEPTED L-meta-42 SHA-256 {digest}", result.stdout)

    def test_distinguish_rejection_and_incomplete(self):
        result, digest = self.check(checker="reject")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"LOCAL REJECTED L-meta-42 SHA-256 {digest}", result.stdout)
        for kwargs in [
            {"checker": "silent"}, {"checker": "changed"},
            {"checker": "wrong-manifest"}, {"guard": "closure"},
        ]:
            with self.subTest(**kwargs):
                result, _ = self.check(**kwargs)
                self.assertEqual(result.returncode, 2)
                self.assertIn("LOCAL CHECK INCOMPLETE", result.stderr)
                self.assertNotIn("LOCAL ACCEPTED", result.stdout)


if __name__ == "__main__":
    unittest.main()
