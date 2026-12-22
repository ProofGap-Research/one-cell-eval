"""One Cell Eval. Build prompts and score structured choices offline."""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import signal
import sys
from threading import current_thread, main_thread
from unicodedata import category

BASE = Path(__file__).resolve().parent / "data"
VERSION = "1.0.0"


def distinct(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate field {key!r}")
        result[key] = value
    return result


def decode(text):
    def reject(token):
        raise ValueError(f"Non-finite number {token}")
    return json.loads(text, object_pairs_hook=distinct, parse_constant=reject)


def check_text(value, field, limit=4000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{field} requires 1–{limit} characters")
    if not all(c.isprintable() or c in "\n\t" or category(c) == "Zs" for c in value):
        raise ValueError(f"Invalid characters in {field}")


def load():
    questions = decode((BASE / "cases.json").read_text(encoding="utf-8"))
    rubric = decode((BASE / "rubric.json").read_text(encoding="utf-8"))
    return validate(questions, rubric)


def validate(questions, rubric):
    if not isinstance(questions, list) or not isinstance(rubric, dict):
        raise ValueError("Expected a list of cases and a rubric object")
    for q in questions:
        if not isinstance(q, dict) or set(q) != {"id", "title", "zh", "question", "cn", "actions", "claims"}:
            raise ValueError("Invalid question fields")
        if not isinstance(q["id"], str) or not re.fullmatch(r"OC[0-9]{2,}", q["id"]):
            raise ValueError("Invalid case identifier")
        for field in ("title", "zh", "question", "cn"):
            check_text(q[field], field)
    bank = {q["id"]: q for q in questions}
    if not bank or set(bank) != set(rubric) or len(bank) != len(questions):
        raise ValueError("Case identifiers do not match the rubric")
    for cid, q in bank.items():
        rk = rubric[cid]
        if not isinstance(rk, dict) or set(rk) != {"measure", "claim", "comment", "remark", "sources"}:
            raise ValueError(f"{cid}: invalid rubric fields")
        for field in ("comment", "remark"):
            check_text(rk[field], field)
        sources = rk["sources"]
        if (not isinstance(sources, list) or not sources or
                any(not isinstance(s, str) or not re.fullmatch(r"S[0-9]{2,}-[A-Z0-9]+", s) for s in sources)
                or len(set(sources)) != len(sources)):
            raise ValueError(f"{cid}: invalid source identifiers")
        for col, tags in (("actions", list("ABC")), ("claims", list("XYZ"))):
            if not isinstance(q[col], list) or any(not isinstance(o, dict) or set(o) != {"tag", "en", "cn"} for o in q[col]):
                raise ValueError(f"{cid}: invalid options")
            if [o["tag"] for o in q[col]] != tags:
                raise ValueError(f"{cid}: invalid option labels")
            for opt in q[col]:
                for lang in ("en", "cn"):
                    check_text(opt[lang], cid)
        if not isinstance(rk["measure"], dict) or set(rk["measure"]) != set("ABC") or rk["claim"] not in list("XYZ"):
            raise ValueError(f"{cid}: invalid key")
        for v in rk["measure"].values():
            if not isinstance(v, dict) or set(v) != {"score", "reason", "why"} or type(v["score"]) is not int:
                raise ValueError(f"{cid}: invalid grading rule")
            for field in ("reason", "why"):
                check_text(v[field], field)
        if sorted(v["score"] for v in rk["measure"].values()) != [0, 1, 2]:
            raise ValueError(f"{cid}: invalid points")
    return bank, rubric


def prompt(q, lang="en"):
    zh = lang == "zh"
    k = "cn" if zh else "en"
    instruction = ("按题设限制，选一项实验或分析，再选一条判断。用一句话说明理由，再给出一个会让你改变判断的结果。"
                   if zh else "Within the stated constraints, choose one experiment or analysis and one claim. Give a reason and a result that would change your mind.")
    schema = {"id": q["id"], "action": "A|B|C", "claim": "X|Y|Z",
              "reason": "…", "reversal": "…"}
    lines = [q["id"] + " · " + q["zh" if zh else "title"], q["cn" if zh else "question"], instruction]
    for col in ("actions", "claims"):
        lines.extend(o["tag"] + ". " + o[k] for o in q[col])
    lines.extend(["只返回一行 JSON 对象，不要 Markdown 或换行。替换所有占位符，每个文本字段不超过 1000 个字符。" if zh else
                  "Return a single-line JSON object without Markdown or line breaks. Replace all placeholders. Limit each text field to 1,000 characters.",
                  json.dumps(schema, ensure_ascii=False)])
    return "\n".join(lines)


def parse(text, bank):
    if len(text) > 100_000:
        raise ValueError("Submission exceeds 100,000 characters")
    rows = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        row = decode(line)
        fields = {"id", "action", "claim", "reason", "reversal"}
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError(f"Line {number}: expected exactly {sorted(fields)}")
        for k in fields:
            check_text(row[k], k, 1000)
        cid = row["id"]
        if cid not in bank or cid in rows:
            raise ValueError(f"Line {number}: unknown or duplicate case {cid!r}")
        if row["action"] not in list("ABC") or row["claim"] not in list("XYZ"):
            raise ValueError(f"{cid}: expected one A–C and one X–Z")
        if any(row[k].strip() in {"…", "..."} for k in ("reason", "reversal")):
            raise ValueError(f"{cid}: replace text placeholders")
        rows[cid] = row
    if not rows:
        raise ValueError("No predictions")
    return rows


def score(rows, rubric, lang="en"):
    reason, note = ("why", "remark") if lang == "zh" else ("reason", "comment")
    details = []
    for cid in sorted(rows):
        row, key = rows[cid], rubric[cid]
        choice = key["measure"][row["action"]]
        best = next(tag for tag, item in key["measure"].items() if item["score"] == 2)
        details.append({"id": cid, "action": choice["score"],
                        "claim": int(row["claim"] == key["claim"]),
                        "feedback": choice[reason], "interpretation": key[note],
                        "reference_action": best, "reference_claim": key["claim"],
                        "reference_reason": key["measure"][best][reason],
                        "evidence_ids": key["sources"]})
    counts = Counter(d["action"] for d in details)
    return {"version": VERSION, "submitted": len(details), "cases": len(rubric),
            "missing": sorted(set(rubric) - rows.keys()), "points": sum(d["action"] + d["claim"] for d in details),
            "possible_on_answered": len(details)*3, "direct_choices": counts[2],
            "unsupported_claims": sum(1-d["claim"] for d in details),
            "free_text_grading": "human review required", "experimental_outcomes": "unverified",
            "details": details}


def pair(left, right, seed=None):
    """Mask the source of two submissions. Retain the key separately."""
    if left.keys() != right.keys():
        raise ValueError("Paired submissions must cover the same cases")
    public, private = [], {}
    for cid in sorted(left):
        a, b = left[cid], right[cid]
        swap = secrets.randbelow(2) if seed is None else seed(cid)
        private[cid] = {"A": "right" if swap else "left", "B": "left" if swap else "right"}
        public.append({"id": cid, "A": b if swap else a, "B": a if swap else b})
    return public, private


def read_submission(path, bank):
    with path.open(encoding="utf-8-sig") as stream:
        return parse(stream.read(100_001), bank)


def supports_private_directory(platform, implementation, version):
    if platform != "nt":
        return True
    first_patch = {(3, 10): 15, (3, 11): 10, (3, 12): 4}
    return implementation == "cpython" and (
        version[:2] >= (3, 13) or version[2] >= first_patch.get(version[:2], 10**6))


def claim_directory(path, rollback):
    """Register cleanup before honoring a console interrupt during mkdir."""
    previous = signal.getsignal(signal.SIGINT)
    delay = current_thread() is main_thread() and previous is signal.default_int_handler
    interrupted = []

    def defer(signum, frame):
        interrupted.append(signum)

    if delay:
        signal.signal(signal.SIGINT, defer)
    try:
        path.mkdir(mode=0o700, exist_ok=False)
        rollback.callback(path.rmdir)
    finally:
        if delay:
            signal.signal(signal.SIGINT, previous)
    if interrupted:
        raise KeyboardInterrupt()


def write_pair(destination, review, mapping):
    """Publish review.json last. Only undo files created by this invocation."""
    if not supports_private_directory(os.name, sys.implementation.name, sys.version_info):
        raise ValueError("On Windows use patched CPython 3.10.15+, 3.11.10+, 3.12.4+ or 3.13+ for blind")
    with ExitStack() as rollback:
        claim_directory(destination, rollback)
        pending = destination / ".review-pending"
        for path, value in ((destination / "private-key.json", mapping), (pending, review)):
            rollback.callback(path.unlink, missing_ok=True)
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(value, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        final = destination / "review.json"
        rollback.callback(final.unlink, missing_ok=True)
        pending.rename(final)
        rollback.pop_all()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    sub.add_parser("check", help="validate the case bank")
    t = sub.add_parser("prompt", help="export a question without revealing the key")
    t.add_argument("id", help="case ID or all")
    t.add_argument("--lang", choices=["en", "zh"], default="en")
    s = sub.add_parser("score", help="grade one JSON object per line")
    s.add_argument("file", type=Path)
    s.add_argument("--lang", choices=["en", "zh"], default="en", help="language of the feedback text")
    s.add_argument("--complete", action="store_true", help="reject submissions missing any cases")
    b = sub.add_parser("blind", help="create paired review files in a NEW directory")
    b.add_argument("left", type=Path)
    b.add_argument("right", type=Path)
    b.add_argument("out", type=Path)
    ns = p.parse_args()
    try:
        bank, key = load()
        if ns.mode == "check":
            print(f"{len(bank)} cases validated · v{VERSION}")
        elif ns.mode == "prompt":
            if ns.id != "all" and ns.id not in bank:
                p.error("Choose a case ID from " + ", ".join(bank))
            qs = bank.values() if ns.id == "all" else [bank[ns.id]]
            print("\n\n".join(prompt(q, ns.lang) for q in qs))
        elif ns.mode == "score":
            entries = read_submission(ns.file, bank)
            if ns.complete and entries.keys() != bank.keys():
                p.error("Incomplete submission")
            print(json.dumps(score(entries, key, ns.lang), indent=2, ensure_ascii=False))
        else:
            left, right = [read_submission(path, bank) for path in (ns.left, ns.right)]
            public, private = pair(left, right)
            write_pair(ns.out, public, private)
            print("Share only review.json with a reviewer after removing identity cues.")
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as err:
        p.error(f"Could not process input: {err}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
