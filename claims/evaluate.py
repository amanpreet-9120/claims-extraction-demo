"""
Accuracy report: compare an extraction and its findings with the answer key from generate.py.

    field accuracy     extracted values that match the printed value exactly
    not read           values the extractor left empty (honest gaps, e.g. the scan in offline mode)
    wrong              values that were read but don't match (the dangerous kind)
    planted caught     planted mistakes that produced the right finding
    false alarms       blocking findings that don't correspond to any planted mistake
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

KIND_TO_CHECK = {"line_math": "line_math", "room_subtotal": "room_subtotal", "duplicate_line": "duplicate_line",
                 "deductible_twice": "deductible_twice", "date_mismatch": "date_mismatch",
                 "missing_photo": "missing_photo", "photo_before_loss": "photo_before_loss"}
HONEST_GAPS = {"scanned"}  # "couldn't read this, a person must" is not a false alarm


def _same(a: Any, b: Any) -> bool:
    if isinstance(b, float) or isinstance(a, float):
        try:
            return abs(float(a) - float(b)) < 0.005
        except (TypeError, ValueError):
            return False
    return str(a).strip().lower() == str(b).strip().lower()


def evaluate(extraction: Dict[str, Any], checks: Dict[str, Any], key: Dict[str, Any]) -> Dict[str, Any]:
    docs, claim = extraction["documents"], key["claim"]
    pairs: List[Tuple[str, Any, Any]] = []  # (label, extracted, expected)

    e, ke = docs["estimate"], key["estimate"]
    got = {ln["no"]: ln for ln in e.get("line_items", [])}
    for kl in ke["line_items"]:
        ln = got.get(kl["no"], {})
        for k in ("room", "code", "description", "qty", "unit", "unit_price", "tax", "rcv", "depreciation", "acv"):
            pairs.append((f"estimate line {kl['no']} {k}", ln.get(k), kl[k if k != "depreciation" else "depreciation"]))
    rt = {r["room"]: r for r in e.get("room_totals", [])}
    for room, t in ke["room_totals"].items():
        for k, kk in (("rcv", "rcv"), ("depreciation", "dep"), ("acv", "acv")):
            pairs.append((f"estimate totals {room} {k}", rt.get(room, {}).get(k), t[kk]))
    for k, v in ke["summary"].items():
        pairs.append((f"estimate summary {k}", (e.get("summary", {}).get(k) or {}).get("value"), v))
    for k, v in (("claim_no", claim["claim_no"]), ("insured", claim["insured"]), ("date_of_loss", claim["date_of_loss"])):
        pairs.append((f"estimate {k}", (e.get(k) or {}).get("value"), v))

    p = docs["policy"]
    for k, v in (("policy_no", claim["policy_no"]), ("insured", claim["insured"]), ("property", claim["property"]),
                 ("policy_start", claim["policy_start"]), ("policy_end", claim["policy_end"]),
                 ("coverage_a", claim["coverage"]["A"]), ("coverage_b", claim["coverage"]["B"]),
                 ("coverage_c", claim["coverage"]["C"]), ("coverage_d", claim["coverage"]["D"]),
                 ("deductible", claim["deductible"])):
        pairs.append((f"policy {k}", (p.get(k) or {}).get("value"), v))
    r = docs["adjuster_report"]
    for k, v in (("date_of_loss", claim["date_of_loss"]), ("date_inspected", "2026-08-16")):
        pairs.append((f"adjuster_report {k}", (r.get(k) or {}).get("value"), v))
    pf, kp = docs["proof_of_loss"], key["proof_of_loss"]
    for k, v in (("policy_no", claim["policy_no"]), ("claim_no", claim["claim_no"]), ("date_of_loss", kp["date_of_loss"]),
                 ("amount_claimed", kp["amount_claimed"]), ("deductible", claim["deductible"]), ("date_signed", kp["date_signed"])):
        pairs.append((f"proof_of_loss {k}", (pf.get(k) or {}).get("value"), v))
    photos = {ph["file"]: ph for ph in docs["photos"]}
    for kph in key["photos"]:
        ph = photos.get(kph["file"], {})
        pairs.append((f"photo {kph['file']} room", ph.get("room"), kph["room"]))
        pairs.append((f"photo {kph['file']} date", ph.get("taken"), kph["taken"]))

    correct = [l for l, a, b in pairs if a is not None and _same(a, b)]
    missing = [l for l, a, b in pairs if a is None]
    wrong = [{"field": l, "extracted": a, "expected": b} for l, a, b in pairs if a is not None and not _same(a, b)]

    findings = checks["findings"]
    caught, missed = [], []
    for pe in key["planted_errors"]:
        hit = next((x["id"] for x in findings if x["check"] == KIND_TO_CHECK[pe["kind"]]), None)
        (caught if hit else missed).append(pe | {"finding": hit})
    planted_checks = set(KIND_TO_CHECK.values())
    false_alarms = [x for x in findings if x["needs_person"] and x["check"] not in planted_checks | HONEST_GAPS]

    return {
        "fields": {"total": len(pairs), "correct": len(correct), "not_read": len(missing), "wrong": len(wrong),
                   "accuracy": round(len(correct) / len(pairs), 4), "wrong_list": wrong,
                   "not_read_list": missing},
        "planted": {"total": len(key["planted_errors"]), "caught": len(caught), "caught_list": caught, "missed_list": missed},
        "false_alarms": false_alarms,
        "source_check": checks["source_check"],
    }
