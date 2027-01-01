import json
from pathlib import Path
import sys


def evaluate(case):
    events = case["events"]
    task, result, token = (case[key] for key in ("task", "result", "expected_token"))
    assert [e["ms"] for e in events] == sorted(e["ms"] for e in events), case["name"]

    def matching(event, result_bound=False):
        return [e for e in events if e["event"] == event and e["task_id"] == task
                and (not result_bound or e.get("result") == result)]

    def t(event):
        found = matching(event)
        return found[0]["ms"] if found else None

    closed, = matching("window_closed")
    starts = {e["operation"] for e in matching("backend_start")}
    commits = {e["effect"] for e in matching("effect_committed")}
    completions = matching("backend_done", result_bound=True)
    receipts = [e for e in matching("front_ack", result_bound=True) if e["endpoint"] == case["route"]]
    conversation = matching("session_append", result_bound=True)

    audio = [e for e in events if e["event"] == "audible"
             and not e["id"].startswith("followup:")]
    correct_audio = [e for e in audio if
                     (e["task_id"], e["id"], e["token"], e["endpoint"], e["complete"])
                     == (task, result, token, case["route"], True)]

    def check_value(records, coverage):
        if records:
            return "PASS" if len(records) == 1 and records[0]["token"] == token else "FAIL"
        return "FAIL" if coverage else "UNVERIFIED"

    delegated = case["kind"] != "short"
    backend = check_value(completions, closed["journal_observed"]) if delegated else "N/A"
    if len(starts) > 1 or len(commits) > 1:
        backend = "FAIL"
    elif delegated and backend == "PASS" and (
        len(starts) != 1 or completions[0]["operation"] not in starts
    ):
        backend = "UNVERIFIED" if not closed["journal_observed"] else "FAIL"
    receipt_timed_out = any(e["endpoint"] == case["route"] for e in matching("ack_timeout", True))
    frontend = "PASS" if receipts else "FAIL" if receipt_timed_out else "UNVERIFIED"
    playback = ("FAIL" if len(audio) > 1 or (audio and not correct_audio)
                else "PASS" if correct_audio and closed["audio_observed"]
                else "FAIL" if closed["audio_observed"] else "UNVERIFIED")
    checks = {
        "backend": backend,
        "conversation": check_value(conversation, closed["journal_observed"]) if delegated else "N/A",
        "frontend": frontend,
        "playback": playback,
    }
    first = correct_audio[0]["ms"] if correct_audio else None
    if case["kind"] == "concurrent":
        followups = [e for e in matching("audible") if
                     (e["id"], e["token"], e["endpoint"], e["complete"])
                     == ("followup:" + task, "七", case["route"], True)]
        ordered = (len(followups) == 1 and len(completions) == 1 and first is not None
                   and t("followup_end") < followups[0]["ms"] < completions[0]["ms"] <= first)
        checks["concurrent"] = "PASS" if ordered else (
            "FAIL" if closed["audio_observed"] and closed["journal_observed"] else "UNVERIFIED")
    if case["kind"] == "reconnect":
        ordered = (len(completions) == 1 and len(receipts) >= 1 and first is not None
                   and t("disconnect") < completions[0]["ms"] < t("reconnect")
                   <= t("result_replay") <= receipts[0]["ms"] <= first)
        checks["reconnect"] = (
            "PASS" if ordered and len(starts) == len(commits) == 1
            else "FAIL" if closed["audio_observed"] and closed["journal_observed"] else "UNVERIFIED")

    def delta(start, end):
        if start is None or end is None:
            return None
        assert start <= end, case["name"]
        return end - start

    first_receipt = receipts[0]["ms"] if receipts else None
    first_done = completions[0]["ms"] if completions else None
    status = "FAIL" if "FAIL" in checks.values() else "UNVERIFIED" if "UNVERIFIED" in checks.values() else "PASS"
    return {
        "case": case["name"], "route": case["route"], "task": task, "result": result,
        "status": status, "checks": checks,
        "first_audio_ms": delta(t("speech_end"), first),
        "backend_to_receipt_ms": delta(first_done, first_receipt),
        "receipt_to_audio_ms": delta(first_receipt, first),
        "channel_ready_to_audio_ms": delta(t("channel_ready"), first),
        "reconnect_to_audio_ms": delta(t("reconnect"), first),
        "phone_pickups": len(matching("phone_pickup")),
        "execution_count": len(starts), "effect_count": len(commits),
    }


with Path(sys.argv[1]).open() as file:
    fixture = json.load(file)
rows = []
for case in fixture["cases"]:
    row = evaluate(case)
    assert all(row[field] == value for field, value in case["want"].items()), row
    rows.append(row)

named = {row["case"]: row for row in rows}
assert named["visible-no-receipt"]["checks"]["conversation"] == "PASS"
assert named["visible-no-receipt"]["checks"]["frontend"] == "FAIL"
assert named["receipt-no-audio"]["checks"]["frontend"] == "PASS"
assert named["receipt-no-audio"]["checks"]["playback"] == "FAIL"
assert named["capture-missing"]["checks"]["playback"] == "UNVERIFIED"
assert named["stale-audio"]["checks"]["playback"] == "FAIL"
assert named["reconnect-once"]["execution_count"] == named["reconnect-once"]["effect_count"] == 1
assert named["reconnect-duplicate"]["execution_count"] == 2
assert named["reconnect-duplicate"]["checks"]["backend"] == "FAIL"

print(json.dumps({
    "version": fixture["version"], "provenance": fixture["provenance"],
    "counts": {label: sum(row["status"] == label for row in rows)
               for label in ("PASS", "FAIL", "UNVERIFIED")},
    "rows": rows,
}, indent=2, sort_keys=True))
