"""Reproduce the frozen M0 candidate and preserve original and derived evidence."""

import argparse
import errno
import json
from collections import Counter
from pathlib import Path
import subprocess

from assess import evaluate
from cases import CASES, run_case
from eval_projection import projection
from fixed_wire import BUNDLE, exercise

ROOT = Path(__file__).resolve().parent
PYTHON = "/usr/bin/python3"
VERSION = "0.1.0-rc.1"
WIRE_CASES = ("normal", "missing-matching-ack")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8")


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                            for row in rows), encoding="utf-8")


def reference(script, args, stdout, cwd=ROOT, stderr=subprocess.PIPE):
    with stdout.open("wb") as out:
        subprocess.run([PYTHON, "-I", "-B", str(script), *map(str, args)],
                       cwd=cwd, stdout=out, stderr=stderr, check=True)


def verify_network_denial():
    # UDP connect only sets the peer in the kernel. It sends no payload and binds no listener.
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        code = probe.connect_ex(("127.0.0.1", 0))
    if code not in (errno.EPERM, errno.EACCES):
        raise RuntimeError(f"expected sandbox network denial, got errno {code}")
    return {"probe": "AF_INET/SOCK_DGRAM connect_ex to 127.0.0.1:0 without sending",
            "errno": code, "error": errno.errorcode[code]}


def assert_expected(case, verdict, markers):
    assert verdict["status"] == case.expected, verdict
    main = verdict["turns"][0]
    if case.failed_check:
        assert main["checks"][case.failed_check] == case.expected, main
        for check in main["checks"]:
            if check != case.failed_check:
                assert main["checks"][check] == "PASS", main
    if case.kind == "reconnect":
        assert verdict["checks"]["reconnect_transport"] == "PASS", verdict
        assert (main["request_attempts"], main["result_send_attempts"],
                main["effect_count"], main["app_receipt_count"],
                main["matched_playback_count"]) == (2, 3, 1, 1, 1), main
        assert main["execution_count"] == (2 if case.fault else 1), main
    if case.fault == "silent":
        assert main["playback_with_signal_count"] == 0
        assert main["captures"][0]["observed_samples"] == 96
    if case.fault == "no-capture":
        assert main["captures"] == [] and not main["capture_available"]
    if case.fault == "stale":
        assert main["captures"][0]["actual_result_id"] != main["result_id"]
        assert main["captures"][0]["frame_sha256"] == markers["frame_sha256"]["松石-19"]
    if case.fault == "truncated":
        assert main["captures"][0]["first_segment_ok"] and not main["captures"][0]["last_segment_ok"]


def counts(statuses):
    measured = Counter(statuses)
    return {key: measured[key] for key in ("PASS", "FAIL", "UNVERIFIED")}


def run(out, require_sandbox):
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError(f"output directory must be empty: {out}")
    probe = verify_network_denial() if require_sandbox else {"probe": "not requested"}
    write_json(out / "sandbox.json", probe)
    reference(ROOT / "references/it_offline.py", [], out / "it.txt", stderr=subprocess.STDOUT)
    it_output = (out / "it.txt").read_text(encoding="utf-8")
    assert "Ran 4 tests" in it_output and it_output.rstrip().endswith("OK")
    reference(ROOT / "references/check.py", [ROOT / "references/fixtures.json"], out / "eval-original.json")
    assert (out / "eval-original.json").read_bytes() == (ROOT / "references/results.json").read_bytes()

    markers = json.loads((ROOT / "expected_markers.json").read_text(encoding="utf-8"))
    scenario_rows = []
    cases = []
    for case in CASES:
        turns, rows = run_case(case)
        scenario_rows.extend(rows)
        cases.append((case, turns))
    write_jsonl(out / "events.jsonl", scenario_rows)
    retained = read_jsonl(out / "events.jsonl")
    verdicts, projected = [], []
    for case, turns in cases:
        rows = [row for row in retained if row["case"] == case.name]
        verdict = evaluate(case, turns, rows, markers)
        assert_expected(case, verdict, markers)
        verdicts.append(verdict)
        projected.extend(projection(case, verdict, rows, markers))
    write_json(out / "verdicts.json", verdicts)
    write_json(out / "eval-projection.json", {
        "version": 1, "provenance": (
            "offline simulator PCM projection; Eval ms fields contain ordinal ticks, "
            "not elapsed time; phone actions unobserved; alias starts joined by original intent"
        ), "cases": projected,
    })
    reference(ROOT / "references/check.py", [(out / "eval-projection.json").resolve()],
              out / "eval-projection-results.json")
    projected_result = json.loads((out / "eval-projection-results.json").read_text(encoding="utf-8"))

    fixed = []
    for name in WIRE_CASES:
        original = out / f"research-{name}.jsonl"
        reference(BUNDLE / "replay.py", ["--case", name, "--emit"], original, cwd=BUNDLE)
        assert original.read_bytes() == (BUNDLE / "fixtures" / f"{name}.expected.jsonl").read_bytes()
        rows, verdict = exercise(name, read_jsonl(original),
                                 read_jsonl(BUNDLE / "fixtures/device-input.jsonl"))
        write_jsonl(out / f"wire-{name}.jsonl", rows)
        fixed.append(verdict)
    write_json(out / "wire-verdicts.json", fixed)

    summary = {
        "version": VERSION,
        "scope": "offline simulated behavior and pinned wire fixtures",
        "integration": {"cases": len(verdicts), "turns": sum(len(row["turns"]) for row in verdicts),
                        "events": len(retained), "counts": counts(row["status"] for row in verdicts)},
        "reference_it": {"tests_passed": 4},
        "reference_eval": json.loads((out / "eval-original.json").read_text(encoding="utf-8"))["counts"],
        "eval_projection": {"rows": len(projected_result["rows"]), "counts": projected_result["counts"]},
        "fixed_wire": {"cases": len(fixed), "counts": counts(row["status"] for row in fixed),
                       "research_timelines_match": True},
    }
    write_json(out / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--require-network-denial", action="store_true")
    opts = parser.parse_args()
    run(opts.output.resolve(), opts.require_network_denial)
