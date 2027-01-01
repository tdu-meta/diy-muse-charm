#!/usr/bin/env python3
"""Replay the two fixed Charm audio fixtures using a virtual clock and PCM sink."""

import argparse
import base64
import binascii
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CASES = ("normal", "missing-matching-ack")
RATE = 24_000
SPLIT = 4096
ACK_MS = 5000
SESSION = "main"
PROVIDER_SESSION = "live-fixture-1"
CONNECTION = "frontend-fixture-1"
DELEGATION = "delegation-fixture-1"
TASK = "task-fixture-1"
RESPONSE = "voice-fixture-1"
TURN = "turn-fixture-1"
PROGRESS_REQUEST = "delegation_update_fixture_progress"
RESULT_REQUEST = "delegation_update_fixture_result"
INPUT_PATTERN = (0, 1, -1, 0x1234, -0x1234, -32768, 32767, 256, -256, 9, -9)
OUTPUT_PATTERN = (0x2345, -0x2345, 2, -2, 300, -300, 2000, 0, 7, -800, 274, 100, -900)
ACK_TYPES = {"session.thinking.appended", "session.instructions.appended", "session.commentary.appended"}


class ReplayError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ReplayError(message)


def jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def decode(value):
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ReplayError("invalid base64") from error
    require(raw and len(raw) % 2 == 0, "PCM16 requires nonempty, even decoded byte length")
    require(encode(raw) == value, "expected canonical base64")
    return raw


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pcm_samples(pattern, count):
    return struct.pack(f"<{count}h", *(pattern[i % len(pattern)] for i in range(count)))


def duration_ms(raw):
    return len(raw) * 1000 / (RATE * 2)


def verify_pcm(raw, pattern, count):
    require(len(raw) == count * 2, "wrong PCM byte count")
    require(raw == pcm_samples(pattern, count), "PCM sample order, value or endianness mismatch")
    require(struct.unpack_from(f"<{len(pattern)}h", raw) == pattern, "wrong signed LE samples")


def relay_split(event):
    # The script slices the base64 string, preserving every other field.
    if len(event["audio"]) <= SPLIT:
        return [event.copy()]
    parts = []
    for offset in range(0, len(event["audio"]), SPLIT):
        part = {**event, "audio": event["audio"][offset:offset + SPLIT]}
        if event.get("event_id"):
            part["event_id"] = f"{event['event_id']}_{offset // SPLIT}"
        parts.append(part)
    return parts


class Replay:
    def __init__(self, device, stimuli, input_pcm, output_pcm):
        self.device_rows, self.stimuli = device, stimuli
        self.input_ref, self.output_ref = input_pcm, output_pcm
        self.events = []
        self.input = bytearray()
        self.provider_output = bytearray()
        self.device_queue = []
        self.device_received = bytearray()
        self.sink = bytearray()
        self.transport_ids = set()
        self.input_lengths, self.output_lengths, self.chunk_lengths = [], [], []
        self.last_capture_ms = None
        self.last_output_ms = None
        self.hello, self.ready = False, False
        self.objective = None
        self.submits = 0
        self.task_completed = False
        self.result_status = "unsent"
        self.waiters = {}
        self.sink_start = None
        self.sink_drain = None
        self.generation_done = False
        self.playback_started = False
        self.playback_done = False
        self.publish_error = False

    def add(self, time, channel, data, direction=None):
        row = {"at_ms": time, "channel": channel}
        if direction:
            row["direction"] = direction
        row["payload"] = data
        self.events.append(row)

    def observe(self, time, event, **fields):
        self.add(time, "simulator_observation", {"event": event, **fields})

    def gateway_down(self, time, event):
        self.add(time, "gcp_wire", event, "gateway_to_relay")
        parts = relay_split(event) if event["type"] == "audio.delta" else [event]
        for part in parts:
            self.add(time, "gcp_wire", part, "relay_to_device")
            if part["type"] == "audio.delta":
                self.receive_chunk(time, part)

    def gateway_up(self, time, event):
        self.add(time, "gcp_wire", event, "device_to_relay")
        self.add(time, "gcp_wire", event, "relay_to_gateway")

    def live(self, time, event, incoming=False):
        self.add(time, "live_wire", event, "live_to_gateway" if incoming else "gateway_to_live")

    def fields(self, event_type, request, kind):
        return dict(provider="openai-live", connectionId=CONNECTION,
                    providerSessionId=PROVIDER_SESSION, taskId=TASK,
                    delegationId=DELEGATION, updateKind=kind, requestId=request,
                    eventType=event_type, taskRequestId=None, requestKind=None)

    def log(self, time, event, fields):
        self.add(time, "gateway_log", {"event": event, **fields})

    def device_input(self, time, msg):
        self.gateway_up(time, msg)
        if msg["type"] == "session.hello":
            require(not self.hello and msg["protocol"] == {"min": "7.0.0", "max": "7.0.0"},
                    "expected one GCP 7.0.0 hello")
            require(msg["client"]["instance_id"] and
                    msg["capabilities"] == ["input.audio", "playback.receipts", "session.heartbeat"]
                    and msg["connection"]["provider"] == "openai-live", "unexpected capability or provider")
            self.hello = True
            self.gateway_down(time, dict(type="session.ready", event_id="gcp-ready",
                                         request_event_id=msg["event_id"], protocol_version="7.0.0",
                                         session_id=SESSION, capabilities=msg["capabilities"],
                                         connection={"lease_generation": 1, "replaced": False}))
            self.live(time, {"type": "session.start", "event_id": "live-start",
                             "session": {"model": "gpt-live-1", "instructions": "Offline fixture.",
                                         "delegation": {"type": "client"}}})
        elif msg["type"] == "input_audio_buffer.append":
            require(self.ready, "wait for voice.ready before appending")
            require(set(msg) == {"type", "event_id", "audio"}, "unexpected input append fields")
            raw = decode(msg["audio"])
            require(len(raw) == 960 and len(msg["audio"]) == 1280 and duration_ms(raw) == 20,
                    "expected 20 ms/960 B/1280 base64 characters per capture chunk")
            if self.last_capture_ms is not None:
                require(time - self.last_capture_ms == 20, "capture timestamps must advance by 20 ms")
            self.last_capture_ms = time
            self.input.extend(raw)
            self.input_lengths.append(len(raw))
            self.live(time, dict(type="session.input_audio.append", event_id="live-" + msg["event_id"],
                                 audio=msg["audio"]))
        else:
            raise ReplayError(f"unexpected device input {msg['type']}")

    def send_update(self, time, kind, content):
        event_type, request = (("session.thinking.append", PROGRESS_REQUEST) if kind == "progress"
                               else ("session.commentary.append", RESULT_REQUEST))
        require(request not in self.waiters, "duplicate provider update")
        fields = self.fields(event_type, request, kind)
        self.waiters[request] = (time, fields)
        if kind == "result":
            require(self.result_status == "unsent", "duplicate result")
            self.result_status = "pending"
        self.live(time, dict(type=event_type, event_id=request, delegation_id=DELEGATION, content=content))
        self.log(time, "realtime.delegation.update_sent", fields)

    def accept_ack(self, time, ack):
        request = ack.get("client_event_id")
        pending = self.waiters.pop(request, None)
        if pending is None:
            self.observe(time, "ack_ignored", client_event_id=request)
            return
        sent, fields = pending
        self.log(time, "realtime.delegation.update_acknowledged", dict(fields, elapsedMs=time - sent))
        if request == RESULT_REQUEST:
            self.result_status = "acknowledged"

    def provider_input(self, time, event):
        self.live(time, event, incoming=True)
        kind = event["type"]
        if kind == "session.started":
            require(self.hello and not self.ready and event["session"]["id"] == PROVIDER_SESSION,
                    "unexpected provider session")
            self.ready = True
            self.gateway_down(time, dict(type="voice.ready", event_id="gcp-voice-ready",
                                         inputSampleRate=RATE, provider="openai", providerLabel="OpenAI",
                                         interruptionPlaysOut=True, pacedOutputAudio=True))
        elif kind == "session.input_transcript.delta":
            require(self.ready and self.input == self.input_ref, "inject transcript only after complete input")
            require(event["start_ms"] < event["end_ms"] and event["delta"], "invalid fixture transcript")
            self.objective = event["delta"]
        elif kind == "session.delegation.created":
            require(self.objective and event["delegation"]["id"] == DELEGATION
                    and event["delegation"]["target"] == "client" and self.submits == 0,
                    "invalid fixture delegation or duplicate submit")
            self.submits += 1
            self.observe(time, "task_submit_stub", task_id=TASK, delegation_id=DELEGATION)
            self.send_update(time, "progress", f"task_id: {TASK}\n请求已受理，尚未完成。")
        elif kind in ACK_TYPES:
            self.accept_ack(time, event)
        elif kind == "session.output_audio.delta":
            self.provider_delta(time, event)
        else:
            raise ReplayError(f"unknown provider stimulus {kind}")

    def backend_completion(self, time, data):
        require(self.submits == 1 and not self.task_completed, "completion requires exactly one task")
        require(PROGRESS_REQUEST not in self.waiters, "fixture progress must already be acknowledged")
        self.task_completed = True
        result = data["result"]
        self.observe(time, "task_completed_stub", task_id=TASK)
        task = dict(id=TASK, workState="completed", status="completed", kind="work",
                    objective=self.objective, revision=2, sessionId=SESSION, turnId=TURN,
                    createdAt=data["started_at_ms"], startedAt=data["started_at_ms"], completedAt=time,
                    elapsedMs=time - data["started_at_ms"], result=result, notificationStatus="none")
        self.gateway_down(time, dict(type="task.completed", event_id="gcp-task-completed", sequence=1, task=task))
        self.send_update(time, "result", f"task_id: {TASK}\nstatus: completed\n"
                         f"pending_permission: false\npending_input: false\n{result}")

    def provider_delta(self, time, event):
        require(self.ready and self.task_completed and not self.generation_done, "unexpected output fixture")
        raw = decode(event["delta"])
        samples = tuple(value for (value,) in struct.iter_unpack("<h", raw))
        rms = math.sqrt(sum(value * value for value in samples) / len(samples))
        require(rms >= 100, "fixture must open the adapter's audio response energy gate")
        if not self.provider_output:
            self.gateway_down(time, dict(type="response.started", event_id="gcp-response-start",
                                         responseId=RESPONSE, turnId=TURN, origin="model"))
        self.provider_output.extend(raw)
        self.output_lengths.append(len(raw))
        self.last_output_ms = time
        self.gateway_down(time, dict(type="audio.delta", event_id=f"gcp-audio-{len(self.output_lengths)}",
                                     responseId=RESPONSE, turnId=TURN, sampleRate=RATE, audio=event["delta"]))

    def receive_chunk(self, time, event):
        require(event["responseId"] == RESPONSE and event["sampleRate"] == RATE, "wrong response or rate")
        require(event["event_id"] not in self.transport_ids, "repeated audio transport event ID")
        self.transport_ids.add(event["event_id"])
        raw = decode(event["audio"])
        require(len(event["audio"]) <= SPLIT, "relay did not cap base64 field")
        self.chunk_lengths.append(len(raw))
        self.device_received.extend(raw)
        self.device_queue.append((time, raw))
        if self.sink_start is None:
            self.sink_start = time + 12
        self.observe(time, "device_buffer_append", response_id=RESPONSE,
                     bytes=len(raw), cumulative_bytes=len(self.device_received))

    def playback_receipt(self, time, msg):
        self.gateway_up(time, msg)
        if msg["responseId"] != RESPONSE or not self.provider_output:
            self.observe(time, "playback_receipt_not_correlated", response_id=msg["responseId"])
            return False
        log_fields = {"responseId": RESPONSE}
        if msg["type"] == "playback.started":
            log_fields.update(turnId=TURN, origin="model")
        if msg["type"] == "playback.ended":
            log_fields.update(accepted=True)
        self.log(time, f"realtime.{msg['type']}", log_fields)
        return True

    def consume(self, time):
        require(self.device_queue, "cannot start an empty sink")
        self.playback_started = True
        self.observe(time, "virtual_sink_started", response_id=RESPONSE)
        self.playback_receipt(time, dict(type="playback.started", event_id="device-play-start", responseId=RESPONSE))

    def drain(self, until):
        if self.sink_start is not None and self.sink_start <= until and not self.playback_started:
            self.consume(self.sink_start)
        if not self.playback_started:
            return
        while self.device_queue:
            received, raw = self.device_queue[0]
            start = max(self.sink_drain or self.sink_start, received)
            end = start + duration_ms(raw)
            if end > until:
                break
            self.device_queue.pop(0)
            self.sink.extend(raw)
            self.sink_drain = end
            self.observe(end, "virtual_sink_consumed", response_id=RESPONSE,
                         bytes=len(raw), cumulative_bytes=len(self.sink))

    def finish_audio(self, time):
        require(self.last_output_ms is not None and time == self.last_output_ms + 1500,
                "invalid fixture output-idle boundary")
        self.generation_done = True
        self.gateway_down(time, dict(type="audio.done", event_id="gcp-audio-done",
                                     responseId=RESPONSE, turnId=TURN))

    def maybe_finish_playback(self, time):
        if not self.generation_done or self.playback_done or not self.sink or self.device_queue:
            return
        require(self.sink == self.output_ref, "virtual playback byte stream mismatch")
        self.playback_done = True
        self.observe(time, "virtual_playback_completed", response_id=RESPONSE, drain_at_ms=self.sink_drain,
                     bytes=len(self.sink), sha256=sha(self.sink))
        self.playback_receipt(time, dict(type="playback.ended", event_id="device-play-end", responseId=RESPONSE))

    def timeout(self, until):
        for request, (sent, fields) in list(self.waiters.items()):
            deadline = sent + ACK_MS
            if deadline > until:
                continue
            del self.waiters[request]
            require(request == RESULT_REQUEST, "fixture progress ACK unexpectedly timed out")
            self.result_status = "timed_out"
            self.publish_error = True
            message = "原生任务更新确认超时"
            self.log(deadline, "realtime.delegation.delivery_failed",
                     dict(fields, elapsedMs=ACK_MS, error=message))
            self.gateway_down(deadline, dict(type="error", event_id="gcp-result-unconfirmed",
                                             message=f"Live 任务消息未确认送达：{message}"))

    def run(self, *, drop_matching=False, omit_output=False, omit_delegation=False, late_ack=False):
        combined = [(row["at_ms"], "device", row["payload"]) for row in self.device_rows]
        combined += [(row["at_ms"], row["inject"], row["payload"]) for row in self.stimuli]
        for time, kind, payload in sorted(combined, key=lambda row: row[0]):
            self.drain(time)
            self.timeout(time)
            if kind == "device":
                self.device_input(time, payload)
            elif kind in {"finish_audio", "backend_completion", "provider"}:
                if omit_delegation and (kind == "backend_completion" or
                                         payload.get("type") == "session.delegation.created" or
                                         kind == "finish_audio" or payload.get("type") in
                                         (ACK_TYPES | {"session.output_audio.delta"})):
                    continue
                if kind == "backend_completion":
                    self.backend_completion(time, payload)
                elif kind == "finish_audio":
                    if not omit_output:
                        self.finish_audio(time)
                else:
                    event_type = payload["type"]
                    if omit_output and event_type == "session.output_audio.delta":
                        continue
                    if event_type in ACK_TYPES and payload.get("client_event_id") == RESULT_REQUEST:
                        if drop_matching or late_ack:
                            continue
                    self.provider_input(time, payload)
            else:
                raise ReplayError(f"unknown fixture input {kind}")
            self.maybe_finish_playback(time)
        self.drain(6000)
        self.timeout(6000)
        if late_ack:
            self.provider_input(6100, dict(type="session.commentary.appended", client_event_id=RESULT_REQUEST))
        require(self.input == self.input_ref and self.input_lengths == [960, 960, 960],
                "capture framing or byte reconstruction mismatch")
        if not omit_output and not omit_delegation:
            require(self.output_lengths == [3840, 960] and self.chunk_lengths == [3072, 768, 960],
                    "unexpected provider or relay output frame sizes")
            require(self.provider_output == self.device_received == self.sink == self.output_ref,
                    "different output bytes across transport layers or sink")
        self.observe(6200, "evidence_summary", task_completed=self.task_completed,
                     backend_submit_count=self.submits, result_receipt=self.result_status,
                     virtual_playback_completed=self.playback_done, actual_playback="unobserved",
                     input_bytes=len(self.input), output_bytes=len(self.device_received))
        return sorted(self.events, key=lambda row: row["at_ms"])


def new_replay():
    input_pcm = (FIXTURES / "capture.s16le.pcm").read_bytes()
    output_pcm = (FIXTURES / "output.s16le.pcm").read_bytes()
    verify_pcm(input_pcm, INPUT_PATTERN, 1440)
    verify_pcm(output_pcm, OUTPUT_PATTERN, 2400)
    return Replay(jsonl(FIXTURES / "device-input.jsonl"), jsonl(FIXTURES / "stimuli.jsonl"), input_pcm, output_pcm)


def select(rows, predicate):
    return [row for row in rows if predicate(row, row["payload"])]


def verify_cases():
    normal_replay, missing_replay = new_replay(), new_replay()
    normal = normal_replay.run()
    missing = missing_replay.run(drop_matching=True)
    require(normal_replay.result_status == "acknowledged" and missing_replay.result_status == "timed_out",
            "cases must disagree on matched provider ACK")
    for model in (normal_replay, missing_replay):
        require(model.submits == 1 and model.task_completed and model.playback_done,
                "task and independent virtual sink must complete once in both cases")
    same = lambda row, msg: row["channel"] in ("gcp_wire", "live_wire") and not (
        msg["type"] == "error" or msg.get("client_event_id") == RESULT_REQUEST)
    require(select(normal, same) == select(missing, same), "missing case changed more than the matched ACK and effects")
    require(len(select(normal, lambda row, msg: msg.get("client_event_id") == RESULT_REQUEST)) == 1
            and not select(missing, lambda row, msg: msg.get("client_event_id") == RESULT_REQUEST),
            "the fault must drop only the matching result ACK")
    for rows in (normal, missing):
        require(len(select(rows, lambda row, msg: msg.get("event") == "ack_ignored"
                           and msg.get("client_event_id") == "delegation_update_fixture_wrong")) == 1,
                "wrong request ID was not ignored")
        require(rows[-1]["payload"]["actual_playback"] == "unobserved", "cannot claim actual playback")
    require(not normal_replay.publish_error and missing_replay.publish_error, "timeout error projection mismatch")
    require(select(missing, lambda row, msg: msg.get("event") == "realtime.delegation.delivery_failed")[0]["at_ms"] == 5800,
            "expected the result timeout at send + 5000 ms")

    ack_only = new_replay()
    ack_only.run(omit_output=True)
    require(ack_only.result_status == "acknowledged" and not ack_only.playback_done and not ack_only.sink,
            "an ACK must never prove virtual playback")
    audio_only = new_replay()
    audio_only.run(omit_delegation=True)
    require(audio_only.submits == 0 and audio_only.result_status == "unsent", "PCM must never create a task")
    delayed = new_replay()
    delayed.run(late_ack=True)
    require(delayed.result_status == "timed_out" and delayed.submits == 1, "late ACK must not undo timeout or resubmit")
    end_before = len(delayed.sink)
    require(not delayed.playback_receipt(6300, {"type": "playback.ended", "event_id": "wrong-response-test",
                                                "responseId": "wrong-response"}),
            "wrong response ID must not correlate")
    require(len(delayed.sink) == end_before, "a receipt must not change the virtual sensor")

    for bad in ("!!==", "AA==", ""):
        try:
            decode(bad)
        except ReplayError:
            continue
        raise ReplayError("invalid base64 or odd PCM byte count accepted")
    swapped = b"".join(normal_replay.input_ref[i:i + 2][::-1] for i in range(0, 2880, 2))
    try:
        verify_pcm(swapped, INPUT_PATTERN, 1440)
    except ReplayError:
        pass
    else:
        raise ReplayError("big-endian bytes passed the little-endian check")
    sample = decode("AAE=") * 1536
    exact = {"audio": encode(sample), "event_id": "exact"}
    require(len(exact["audio"]) == 4096 and relay_split(exact) == [exact], "4096-char boundary must stay intact")
    long = {"audio": encode(sample + b"\x00\x00"), "event_id": "over"}
    require([row["event_id"] for row in relay_split(long)] == ["over_0", "over_1"]
            and b"".join(decode(row["audio"]) for row in relay_split(long)) == sample + b"\x00\x00",
            "4096+ tail boundary must split and retain final padding")
    return dict(zip(CASES, (normal, missing)))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", choices=CASES, help="filter the emitted or reported case")
    cli.add_argument("--emit", action="store_true", help="emit the selected case as JSON Lines")
    options = cli.parse_args()
    if options.emit and not options.case:
        cli.error("--emit requires --case")
    try:
        timelines = verify_cases()
        for case, rows in timelines.items():
            expected = jsonl(FIXTURES / f"{case}.expected.jsonl")
            if rows != expected:
                mismatch = next((i + 1 for i, pair in enumerate(zip(rows, expected)) if pair[0] != pair[1]), None)
                raise ReplayError(f"{case} timeline mismatch at {mismatch or 'line count'}")
        if options.emit:
            for row in timelines[options.case]:
                print(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
        else:
            for case, rows in timelines.items():
                if options.case is None or options.case == case:
                    summary = rows[-1]["payload"]
                    print(f"PASS {case}: {len(rows)} events; receipt={summary['result_receipt']}; "
                          f"virtual playback={summary['virtual_playback_completed']}; actual playback=unobserved")
            print("PASS byte order, capture framing, relay splitting/reassembly, wrong/late IDs, "
                  "ACK without playback, PCM without delegation, zero automatic redispatches")
    except (ReplayError, KeyError, TypeError, OSError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
