"""Adjudicate retained observations without using Relay send or render claims as PCM."""

from base64 import b64decode
from collections import Counter
from dataclasses import asdict
from hashlib import sha256

PASS, FAIL, UNVERIFIED, NA = "PASS", "FAIL", "UNVERIFIED", "N/A"


def events(rows, source, event):
    return [row for row in rows if row["source"] == source and row["event"] == event]


def has_identity(row, identity):
    return all(row.get(key) == value for key, value in asdict(identity).items())


def validate_transport(rows):
    online = False
    session = None
    seq = 0
    attempts = Counter()
    for row in (row for row in rows if row["source"] == "transport"):
        if row["event"] == "connect":
            assert not online and row["session"] != session, row
            session, online, seq = row["session"], True, 0
        elif row["event"] == "disconnect":
            assert online and row["session"] == session and row["last_seq"] == seq, row
            online = False
        else:
            assert row["session"] == session and row["delivered"] == online, row
            if online:
                seq += 1
            assert row["seq"] == (seq if online else None), row
            key = row["event"], row["task_id"], row["result_id"], row["endpoint_id"]
            attempts[key] += 1
            assert row["attempt"] == attempts[key], row


def capture_streams(pcm, identity, expected, sample_count, execution_id):
    slot = identity.result_id
    starts = [row for row in events(pcm, "capture", "capture_open")
              if row["intended_result_id"] == slot]
    observations = []
    for start in starts:
        stream = start["stream"]
        frames = [row for row in events(pcm, "capture", "pcm_frame") if row["stream"] == stream]
        ends = [row for row in events(pcm, "capture", "capture_close") if row["stream"] == stream]
        raw = [b64decode(row["pcm_b64"], validate=True) for row in frames]
        frame_hashes = [sha256(data).hexdigest() for data in raw]
        observed_samples = sum(len(data) // 2 for data in raw)
        framed = (
            len(ends) == 1
            and start["tick"] < ends[0]["tick"]
            and all(start["tick"] < row["tick"] < ends[0]["tick"] for row in frames)
            and ends[0]["observed_samples"] == observed_samples
            and all(len(data) == sample_count * 2 for data in raw)
            and [row["frame_index"] for row in frames] == list(range(len(raw)))
            and [row["sample_offset"] for row in frames]
            == [i * sample_count for i in range(len(raw))]
        )
        provenance_fields = ("task_id", "result_id", "endpoint_id", "intent_id",
                             "execution_id", "observed_endpoint", "intended_result_id")
        bound = (has_identity(start, identity)
                 and start["execution_id"] == execution_id
                 and start["observed_endpoint"] == identity.endpoint_id
                 and all(row[field] == start[field] for row in frames + ends
                         for field in provenance_fields))
        observations.append({
            "stream": stream, "actual_task_id": start["task_id"],
            "actual_result_id": start["result_id"], "endpoint": start["observed_endpoint"],
            "execution_id": start["execution_id"], "observed_samples": observed_samples,
            "present_signal": any(any(data) for data in raw), "frame_sha256": frame_hashes,
            "first_segment_ok": bool(frames) and frames[0]["frame_index"] == 0
                                and frame_hashes[0] == expected[0],
            "last_segment_ok": bool(frames) and frames[-1]["frame_index"] == len(expected) - 1
                               and frame_hashes[-1] == expected[-1],
            "complete_expected_pcm": bound and framed and frame_hashes == expected,
            "first_frame_tick": frames[0]["tick"] if frames else None,
            "last_frame_tick": frames[-1]["tick"] if frames else None,
        })
    return observations


def evidence_status(valid, contradicted, covered):
    if contradicted:
        return FAIL
    if valid:
        return PASS
    return FAIL if covered else UNVERIFIED


def assess_turn(rows, turn, markers):
    identity = turn.identity

    def bound(source, event):
        return [row for row in events(rows, source, event) if has_identity(row, identity)]

    def intent(event):
        return [row for row in events(rows, "upstream", event)
                if row["intent_id"] == identity.intent_id]

    window, = bound("operator", "observation_window_closed")
    journal_covered = window["journal_observed"]
    starts = {row["execution_id"] for row in intent("execution_started")}
    effects = {row["effect_id"] for row in intent("effect_committed")}
    completion = bound("upstream", "execution_done")
    execution_id = completion[0]["execution_id"] if completion else None
    good_backend = (
        len(completion) == len(starts) == len(effects) == 1
        and execution_id in starts and completion[0]["token"] == turn.token
        and any(has_identity(row, identity) and row["execution_id"] == execution_id
                for row in intent("effect_committed"))
    )
    backend = evidence_status(
        good_backend, len(starts) > 1 or len(effects) > 1 or (bool(completion) and not good_backend),
        journal_covered,
    ) if turn.delegated else (FAIL if starts or effects else NA)

    writes = bound("conversation", "result_written")
    good_write = (len(writes) == 1 and writes[0]["token"] == turn.token
                  and writes[0]["execution_id"] == execution_id and bool(completion)
                  and completion[0]["tick"] < writes[0]["tick"])
    conversation = evidence_status(good_write, bool(writes) and not good_write,
                                   journal_covered) if turn.delegated else NA

    app = bound("endpoint", "app_receipt")
    receipt = bound("relay", "receipt_recorded")
    good_receipt = (len(app) == len(receipt) == 1 and
                    app[0]["issuer_endpoint"] == identity.endpoint_id and
                    app[0]["execution_id"] == receipt[0]["execution_id"] == execution_id and
                    app[0]["tick"] < receipt[0]["tick"] < window["tick"])
    frontend = evidence_status(good_receipt, len(app) > 1 or len(receipt) > 1,
                               window["receipt_observed"])

    coverage, = [row for row in events(rows, "capture", "capture_window_closed")
                 if row["observed_endpoint"] == identity.endpoint_id]
    captures = capture_streams(rows, identity, markers["frame_sha256"][turn.token],
                               markers["samples_per_frame"], execution_id)
    observed_pcm = len(captures) == 1 and captures[0]["complete_expected_pcm"]
    playback = evidence_status(observed_pcm and coverage["available"],
                               bool(captures) and not observed_pcm, coverage["available"])
    request, = bound("relay", "request_decoded")
    speech_end, = bound("operator", "input_supplied")
    decoded = (speech_end["tick"] < request["tick"]
               and speech_end["original_utterance"] == request["original_utterance"]
               and request["prompt_key"] == turn.key)
    message_counts = {
        label: len(bound("transport", event))
        for label, event in (
            ("request_attempts", "request_send"),
            ("result_send_attempts", "result_send"),
            ("receipt_send_attempts", "receipt_send"),
        )
    }
    return {
        **asdict(identity), "prompt_key": turn.key, "expected_token": turn.token,
        "checks": {"input": PASS if decoded else FAIL, "backend": backend,
                   "conversation": conversation, "frontend": frontend, "playback": playback},
        "execution_count": len(starts), "effect_count": len(effects),
        "app_receipt_count": len(app), "capture_stream_count": len(captures),
        "playback_with_signal_count": sum(capture["present_signal"] for capture in captures),
        "matched_playback_count": sum(capture["complete_expected_pcm"] for capture in captures),
        "capture_available": coverage["available"], "captures": captures,
        "execution_id": execution_id, "speech_end_tick": speech_end["tick"],
        "receipt_tick": app[0]["tick"] if app else None,
        "completion_tick": completion[0]["tick"] if completion else None,
        "first_matching_frame_tick": captures[0]["first_frame_tick"] if observed_pcm else None,
        "last_matching_frame_tick": captures[0]["last_frame_tick"] if observed_pcm else None,
        **message_counts,
    }


def before(*ticks):
    return all(tick is not None for tick in ticks) and list(ticks) == sorted(set(ticks))


def reconnect_check(main, rows):
    def matched(source, event):
        return [row for row in events(rows, source, event)
                if row.get("task_id") == main["task_id"]]

    disconnect, = matched("transport", "disconnect")
    restore, = matched("transport", "connect")
    requests = matched("transport", "request_send")
    results = matched("transport", "result_send")
    receipt, = matched("endpoint", "app_receipt")
    deduped, = matched("relay", "request_deduplicated")
    replayed, = matched("endpoint", "result_deduplicated")
    covered = (
        len(requests) == 2 and len(results) == 3
        and requests[0]["session"] == disconnect["session"] == results[0]["session"]
        and requests[1]["session"] == restore["session"] == receipt["session"]
        and not results[0]["delivered"] and results[0]["seq"] is None
        and all(row["delivered"] and row["session"] == restore["session"] for row in results[1:])
        and requests[0]["frames_pcm_b64"] == requests[1]["frames_pcm_b64"]
        and all(row["frames_pcm_b64"] == results[0]["frames_pcm_b64"] for row in results[1:])
        and deduped["attempt"] == requests[1]["attempt"]
        and replayed["attempt"] == receipt["attempt"] == results[2]["attempt"]
        and before(requests[0]["tick"], disconnect["tick"], main["completion_tick"],
                   results[0]["tick"], restore["tick"], requests[1]["tick"], deduped["tick"],
                   results[1]["tick"], results[2]["tick"], replayed["tick"],
                   receipt["tick"], main["first_matching_frame_tick"])
    )
    return PASS if covered else FAIL


def evaluate(case, turns, rows, markers):
    assert [row["tick"] for row in rows] == list(range(1, len(rows) + 1))
    assert len({row["event_id"] for row in rows}) == len(rows)
    validate_transport(rows)
    results = [assess_turn(rows, turn, markers) for turn in turns]
    checks = {}
    main = results[0]
    if case.kind == "short":
        sessions = {row["session"] for row in events(rows, "transport", "request_send")}
        checks["two_turns"] = PASS if len(sessions) == 1 and before(
            main["speech_end_tick"], main["last_matching_frame_tick"],
            results[1]["speech_end_tick"], results[1]["first_matching_frame_tick"],
        ) else FAIL
    if case.kind == "concurrent":
        gate, = events(rows, "operator", "gate_confirmed_pending")
        release, = events(rows, "upstream", "gate_released")
        ready, = events(rows, "operator", "voice_channel_ready")
        followup = results[1]
        checks["concurrent"] = PASS if gate["execution_id"] == release["execution_id"] and before(
            gate["tick"], followup["speech_end_tick"], followup["first_matching_frame_tick"],
            followup["last_matching_frame_tick"], ready["tick"], release["tick"],
            main["completion_tick"], main["first_matching_frame_tick"],
        ) else FAIL
    if case.kind == "reconnect":
        checks["reconnect_transport"] = reconnect_check(main, rows)
    statuses = list(checks.values()) + [value for turn in results for value in turn["checks"].values()]
    status = FAIL if FAIL in statuses else UNVERIFIED if UNVERIFIED in statuses else PASS
    return {"case": case.name, "kind": case.kind, "status": status, "checks": checks, "turns": results}
