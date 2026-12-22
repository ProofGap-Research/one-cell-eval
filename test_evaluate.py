import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import evaluate as ev

HERE = Path(__file__).resolve().parent


class Evaluation(unittest.TestCase):
    def setUp(self):
        self.bank, self.key = ev.load()
        self.a, self.b = [ev.read_submission(HERE / "examples" / (name + ".jsonl"), self.bank)
                          for name in ("alpha", "beta")]

    def test_examples(self):
        for rows, points in [(self.a, 16), (self.b, 13)]:
            result = ev.score(rows, self.key)
            self.assertEqual(result["points"], points)
            self.assertEqual(result["possible_on_answered"], 18)
            self.assertEqual(result["experimental_outcomes"], "unverified")

    def test_score_range(self):
        for cid, q in self.bank.items():
            values = [ev.score({cid: dict(self.a[cid], action=a, claim=c)}, self.key)["points"]
                      for a in "ABC" for c in "XYZ"]
            self.assertEqual(sorted(values), [0, 0, 1, 1, 1, 2, 2, 2, 3])
            self.assertNotIn("sources", q)
            for lang in ("en", "zh"):
                p = ev.prompt(q, lang)
                self.assertNotIn(self.key[cid]["comment"], p)
                self.assertNotIn(self.key[cid]["remark"], p)
                self.assertIn("一行 JSON" if lang == "zh" else "single-line JSON", p)

    def test_bilingual_feedback(self):
        for lang, reason, note in [("zh", "why", "remark"), ("en", "reason", "comment")]:
            result = ev.score(self.b, self.key, lang)
            for entry in result["details"]:
                cid = entry["id"]
                ref = self.key[cid]
                best = entry["reference_action"]
                self.assertEqual(ref["measure"][best]["score"], 2)
                self.assertEqual(entry["reference_reason"], ref["measure"][best][reason])
                self.assertEqual(entry["feedback"], ref["measure"][self.b[cid]["action"]][reason])
                self.assertEqual(entry["interpretation"], ref[note])
                self.assertEqual(entry["reference_claim"], ref["claim"])
                self.assertEqual(entry["evidence_ids"], ref["sources"])
            self.assertEqual(result["points"], 13)

    def test_missing(self):
        r = ev.score({"OC01": self.a["OC01"]}, self.key)
        self.assertEqual(len(r["missing"]), 5)
        self.assertEqual(r["possible_on_answered"], 3)

    def test_bad_bank(self):
        for field, value in [("cn", ""), ("claims", [None]), ("id", "__proto__"), ("sources", ["S01-A50"])]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ev.validate([dict(self.bank["OC01"], **{field: value})], {"OC01": self.key["OC01"]})
        for field, value in [("sources", []), ("claim", "XY"), ("sources", ["S01-V0", "S01-V0"]), ("remark", None)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                ev.validate([self.bank["OC01"]], {"OC01": dict(self.key["OC01"], **{field: value})})
        self.key["OC01"]["measure"]["A"]["score"] = True
        with self.assertRaises(ValueError):
            ev.validate(list(self.bank.values()), self.key)

    def test_require_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            answer = Path(temp) / "partial.jsonl"
            answer.write_text(json.dumps(self.a["OC03"]), encoding="utf-8-sig")
            command = [sys.executable, str(HERE / "evaluate.py"), "score", str(answer)]
            result = json.loads(subprocess.run(command, check=True, capture_output=True).stdout)
            self.assertEqual(result["submitted"], 1)
            rejected = subprocess.run(command + ["--complete"], capture_output=True)
            self.assertEqual(rejected.returncode, 2)
            self.assertIn(b"Incomplete submission", rejected.stderr)

    def test_bad_submissions(self):
        row = self.a["OC01"]
        for field, value in [("id", "OC98"), ("reason", ""), ("claim", "XY"),
                             ("reason", "…"), ("action", 3), ("action", "AB"),
                             ("action", "D"), ("reversal", "\x00"), ("extra", "hi")]:
            with self.subTest(key=field), self.assertRaises(ValueError):
                ev.parse(json.dumps(dict(row, **{field: value})), self.bank)
        for value in ["", "{", "null", '{"id":"a","id":"b"}', "NaN", " " * 100001,
                      json.dumps(row) + "\n" + json.dumps(row)]:
            with self.assertRaises(ValueError):
                ev.parse(value, self.bank)

    def test_blind_pair(self):
        for order in (0, 1):
            review, key = ev.pair(self.a, self.b, lambda _: order)
            self.assertEqual(len(review), 6)
            self.assertNotIn("private-key", json.dumps(review))
            self.assertEqual(key["OC01"]["A"], "right" if order else "left")
            self.assertEqual(review[0]["A"], self.b["OC01"] if order else self.a["OC01"])
        self.b.pop("OC01")
        with self.assertRaises(ValueError):
            ev.pair(self.a, self.b)

    def test_typographic_spaces(self):
        for space in ("\u202f", "\u00a0", "\u3000", "\u2009"):
            reason = "25" + space + "°C"
            self.a["OC01"]["reason"] = reason
            self.a["OC02"]["reversal"] = reason
            raw = "\n".join(json.dumps(row, ensure_ascii=False) for row in self.a.values())
            parsed = ev.parse(raw, self.bank)
            self.assertEqual(ev.score(parsed, self.key)["points"], 16)
            review, _ = ev.pair(parsed, self.b, lambda _: 0)
            self.assertEqual(review[0]["A"]["reason"], reason)
            self.assertEqual(review[1]["A"]["reversal"], reason)
            for bad in [space, "a\x00b", "a\u202eb"]:
                with self.assertRaises(ValueError):
                    ev.check_text(bad, "reason")

    def test_windows_permissions(self):
        for minor, patchlevel in [(10, 15), (11, 10), (12, 4)]:
            self.assertFalse(ev.supports_private_directory("nt", "cpython", (3, minor, patchlevel - 1)))
            self.assertTrue(ev.supports_private_directory("nt", "cpython", (3, minor, patchlevel)))
        self.assertTrue(ev.supports_private_directory("nt", "cpython", (3, 13, 0)))
        self.assertFalse(ev.supports_private_directory("nt", "unknown", (3, 14, 0)))
        with tempfile.TemporaryDirectory() as temp, patch.object(ev, "supports_private_directory", return_value=False):
            out = Path(temp) / "review"
            with self.assertRaises(ValueError):
                ev.write_pair(out, [], {})
            self.assertFalse(out.exists())

    @unittest.skipUnless(ev.supports_private_directory(os.name, sys.implementation.name, sys.version_info),
                         "Requires a Windows runtime with protected mkdir or POSIX")
    def test_retry_partial_write(self):
        review, mapping = ev.pair(self.a, self.b)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "paired"
            original = json.dump

            def stop_second(value, stream, **kw):
                if value is review:
                    stream.write("[")
                    raise OSError("review write interrupted")
                original(value, stream, **kw)

            with patch.object(ev.json, "dump", side_effect=stop_second), self.assertRaises(OSError):
                ev.write_pair(out, review, mapping)
            self.assertFalse(out.exists())
            rename = Path.rename

            def interrupt_after_rename(src, dest):
                rename(src, dest)
                raise KeyboardInterrupt()

            with patch.object(Path, "rename", new=interrupt_after_rename), self.assertRaises(KeyboardInterrupt):
                ev.write_pair(out, review, mapping)
            self.assertFalse(out.exists())
            mkdir, opener = Path.mkdir, Path.open

            def ctrl_c_at_creation(directory, *args, **kw):
                mkdir(directory, *args, **kw)
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)

            def interrupt_open(path, *args, **kw):
                opener(path, *args, **kw).close()
                raise KeyboardInterrupt()

            with patch.object(Path, "mkdir", new=ctrl_c_at_creation), self.assertRaises(KeyboardInterrupt):
                ev.write_pair(out, review, mapping)
            self.assertFalse(out.exists())
            with patch.object(Path, "open", new=interrupt_open), self.assertRaises(KeyboardInterrupt):
                ev.write_pair(out, review, mapping)
            self.assertFalse(out.exists())
            ev.write_pair(out, review, mapping)
            self.assertEqual(json.loads((out / "review.json").read_text(encoding="utf-8")), review)
            self.assertEqual(json.loads((out / "private-key.json").read_text(encoding="utf-8")), mapping)

    @unittest.skipUnless(ev.supports_private_directory(os.name, sys.implementation.name, sys.version_info),
                         "Requires a Windows runtime with protected mkdir or POSIX")
    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "paired"
            command = [sys.executable, str(HERE / "evaluate.py"), "blind",
                       "examples/alpha.jsonl", "examples/beta.jsonl", str(out)]
            subprocess.run(command, check=True, cwd=HERE, capture_output=True)
            saved = (out / "private-key.json").read_bytes()
            self.assertNotEqual(subprocess.run(command, cwd=HERE, capture_output=True).returncode, 0)
            self.assertEqual(saved, (out / "private-key.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
