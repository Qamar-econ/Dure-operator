"""Real farmers' messages -> training data: how the Small AI keeps learning from the field, with a person in the loop.

  python field_labels.py export path/to/dure.db [labels.csv]
      The farmer SMS Dure was least sure about: questions it handed to the officer, messages it did not understand,
      polite refusals, complaints, and anything read with low confidence. Only the text and what Dure read are
      exported (no phone numbers, no names). Open labels.csv in a spreadsheet and fill label_act (and label_topic
      for questions and complaints); leave a row empty to skip it.

  python field_labels.py rows labels.csv
      The labelled rows become training rows (field_v5.jsonl, added with: gen_reader_v5.py 6000 phrase_v5.jsonl
      field_v5.jsonl) and every fifth row a held-out test case (test_field.json), so a retrained model is also
      scored on real messages it never saw. SMS text is erased after the retention period, so export regularly.

  python field_labels.py prefs path/to/dure.db [prefs_review.jsonl]
      Review mode's decisions as preference pairs for the answer task (Small AI's answer vs the operator's own).
"""
from __future__ import annotations

import csv
import json
import sqlite3
import sys

SYSTEM = "Read this SMS to Dure, a coffee market. Reply with one line of JSON."
UNSURE = {"handoff", "unknown", "off_topic", "complaint", "other_language", "not_understood"}


def export(db: str, out: str = "labels.csv") -> None:
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    rows = c.execute("SELECT m.id, m.text, m.parsed FROM messages m JOIN participants p ON p.phone=m.phone "
                     "WHERE m.direction='in' AND p.role='farmer' AND m.parsed IS NOT NULL "
                     "AND m.text NOT LIKE '[erased%' AND m.text NOT LIKE '[photo%' ORDER BY m.id").fetchall()
    n = 0
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "text", "dure_read", "confidence", "label_act", "label_topic"])
        for r in rows:
            d = json.loads(r["parsed"])
            conf = d.get("confidence") or 0
            if d.get("intent") in UNSURE or conf < 0.7:
                w.writerow([r["id"], r["text"], d.get("intent"), conf, "", ""]); n += 1
    print(f"{n} messages to label -> {out}")


def rows(path: str) -> None:
    train, test = [], []
    for i, r in enumerate(x for x in csv.DictReader(open(path, encoding="utf-8")) if x["label_act"].strip()):
        y = {"act": r["label_act"].strip()}
        if r["label_topic"].strip():
            y["topic"] = r["label_topic"].strip()
        (test if i % 5 == 4 else train).append(("none", r["text"], y))
    with open("field_v5.jsonl", "w", encoding="utf-8") as f:
        for ctx, t, y in train:
            f.write(json.dumps({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"ctx={ctx}\n{t}"},
                                             {"role": "assistant", "content": json.dumps(y, separators=(",", ":"))}]},
                               ensure_ascii=False) + "\n")
    json.dump([list(x) for x in test], open("test_field.json", "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"{len(train)} training rows, {len(test)} held-out test cases")


def prefs(db: str, out: str = "prefs_review.jsonl") -> None:
    """Review mode (ai.review_replies) -> preference pairs for the answer task. "Send it" marks the Small AI's answer
    as good, or, when the operator edited it first, gives a pair (edit chosen, draft rejected); "I'll reply myself" plus the operator's own SMS to that farmer within a day gives a better answer
    (chosen) against the Small AI's (rejected). Text only: no phone numbers or names leave the database."""
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    n_ok = n_pair = 0
    with open(out, "w", encoding="utf-8") as f:
        for a in c.execute("SELECT * FROM approvals WHERE action='review_reply' AND status IN ('approved','rejected') "
                           "ORDER BY id").fetchall():
            p = json.loads(a["params"] or "{}")
            row = {"asked": p.get("asked", ""), "ai": p.get("text", ""), "verdict": a["status"]}
            if a["status"] == "approved" and p.get("edited"):
                row["operator"] = p["edited"]          # the operator corrected the draft before sending
                row["verdict"] = "edited"
                n_pair += 1
            elif a["status"] == "rejected":
                ph = c.execute("SELECT phone FROM participants WHERE id=?", (p.get("farmer_id"),)).fetchone()
                own = c.execute("SELECT text FROM messages WHERE phone=? AND direction='out' AND created_at>=? AND "
                                "created_at<=datetime(?, '+1 day') AND COALESCE(parser,'') NOT LIKE 'answer%' AND "
                                "COALESCE(parser,'') NOT LIKE 'complaint%' ORDER BY id LIMIT 1",
                                (ph["phone"] if ph else "", a["resolved_at"], a["resolved_at"])).fetchone() if ph else None
                if not own:
                    continue
                row["operator"] = own["text"]
                n_pair += 1
            else:
                n_ok += 1
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{n_ok} answers the operator sent as written, {n_pair} pairs where the operator wrote a better one -> {out}")


if __name__ == "__main__":
    {"export": lambda: export(*sys.argv[2:4]), "rows": lambda: rows(sys.argv[2]),
     "prefs": lambda: prefs(*sys.argv[2:4])}[sys.argv[1]]()
