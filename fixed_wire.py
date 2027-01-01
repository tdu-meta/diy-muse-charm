"""Pinned Qwen 2.3.0 fixture adapter. This module opens no network connections."""

from base64 import b64decode
from hashlib import sha256
from pathlib import Path

from assess import events
from model import Answer, Device, Identity, InProcessLink, MacRelay, PcmCapture, Request, Trace
from fixtures import b64

VERSION = "7.0.0"
RATE = 24000
AUDIO_B64_LIMIT = 4096
RESULT_ACK_TIMEOUT_MS = 5000
COMMIT = "399fda964338fa8fa3a683a3330bda230a79efca"
BUNDLE = Path(__file__).resolve().parent / "references/research/charm-audio-replay"


def pcm(value):
    decoded = b64decode(value, validate=True)
    if not decoded or len(decoded) % 2 or b64(decoded) != value:
        raise ValueError("expected canonical base64 of complete signed PCM16LE samples")
    return decoded


class FixedWireUpstream:
    """The same Relay upstream port, driven by inner messages of a fixed fixture."""

    def __init__(self, trace, timeline, device_input):
        self.trace = trace
        self.timeline = timeline
        self.device_input = device_input
        self.endpoint_id = device_input[0]["payload"]["client"]["instance_id"]
        self.provider_session, self.session_id, self.uplink = self.handshake()
        self.identity = None
        self.execution_id = "fixture-operation-1"
        self.summary = {}

    def by_type(self, direction, type_name):
        return [row for row in self.timeline if row.get("direction") == direction
                and row["payload"].get("type") == type_name]

    def handshake(self):
        hello = self.device_input[0]["payload"]
        ready_row, = self.by_type("relay_to_device", "session.ready")
        ready = ready_row["payload"]
        voice_row, = self.by_type("relay_to_device", "voice.ready")
        voice = voice_row["payload"]
        live, = self.by_type("live_to_gateway", "session.started")
        assert hello["type"] == "session.hello" and hello["protocol"] == {"min": VERSION, "max": VERSION}
        assert ready["protocol_version"] == VERSION and ready["request_event_id"] == hello["event_id"]
        assert {"input.audio", "playback.receipts"} <= set(ready["capabilities"]) <= set(hello["capabilities"])
        assert voice["inputSampleRate"] == RATE and hello["connection"]["provider"] == "openai-live"
        uplink = [row["payload"] for row in self.device_input[1:]]
        assert all(row["type"] == "input_audio_buffer.append" for row in uplink)
        assert voice_row["at_ms"] < self.device_input[1]["at_ms"]
        assert uplink == [row["payload"] for row in self.by_type(
            "relay_to_gateway", "input_audio_buffer.append")]
        assert [p["audio"] for p in uplink] == [row["payload"]["audio"] for row in self.by_type(
            "gateway_to_live", "session.input_audio.append")]
        self.trace.log("fixed_adapter", "gcp_negotiated", hello_payload=hello,
                       ready_payload=ready, voice_ready_payload=voice,
                       provider_session_id=live["payload"]["session"]["id"])
        frames = tuple(pcm(p["audio"]) for p in uplink)
        assert [len(frame) for frame in frames] == [960, 960, 960]
        return live["payload"]["session"]["id"], ready["session_id"], frames

    def decode(self, frames):
        if frames != self.uplink:
            raise ValueError("Relay input does not match the fixture PCM sent on wire")
        transcript, = self.by_type("live_to_gateway", "session.input_transcript.delta")
        return "fixed-fixture", transcript["payload"]["delta"]

    def reply(self, prompt_key):
        return None

    def start(self, identity, prompt_key, utterance):
        assert prompt_key == "fixed-fixture" and identity.endpoint_id == self.endpoint_id
        delegated, = self.by_type("live_to_gateway", "session.delegation.created")
        self.identity = identity
        self.trace.log("fixed_adapter", "backend_stub_dispatched", identity,
                       execution_id=self.execution_id, original_utterance=utterance,
                       delegation_payload=delegated["payload"])
        return self.execution_id

    def check_provider_receipt(self, commentary):
        sent = commentary["payload"]
        request_id = sent["event_id"]
        sent_at = commentary["at_ms"]
        deadline = sent_at + RESULT_ACK_TIMEOUT_MS
        checkpoints = {"realtime.delegation.update_acknowledged",
                       "realtime.delegation.delivery_failed"}
        diagnostic, = [row for row in self.timeline if row["channel"] == "gateway_log"
                       and row["payload"]["event"] in checkpoints
                       and row["payload"].get("requestId") == request_id]
        fields = diagnostic["payload"]
        assert fields["providerSessionId"] == self.provider_session
        assert fields["taskId"] == self.identity.task_id
        assert fields["delegationId"] == sent["delegation_id"]
        match_at = None
        rejected_ids = []
        for row in self.by_type("live_to_gateway", "session.commentary.appended"):
            ack_id = row["payload"]["client_event_id"]
            at = row["at_ms"]
            if ack_id == request_id and sent_at <= at < deadline and match_at is None:
                match_at = at
                event = "commentary_receipt_matched"
            else:
                rejected_ids.append(ack_id)
                event = "commentary_receipt_ignored"
            self.trace.log("fixed_adapter", event, self.identity, request_id=request_id,
                           fixture_at_ms=at, provider_session_id=self.provider_session,
                           ack_payload=row["payload"])
        assert rejected_ids, "fixture must exercise a mismatched commentary ID"
        if match_at is None:
            assert diagnostic["at_ms"] == deadline
            assert fields["event"] == "realtime.delegation.delivery_failed"
            self.trace.log("fixed_adapter", "commentary_receipt_timeout", self.identity,
                           request_id=request_id, fixture_at_ms=deadline,
                           provider_session_id=self.provider_session)
        else:
            assert diagnostic["at_ms"] == match_at
            assert fields["event"] == "realtime.delegation.update_acknowledged"
        return {
            "commentary_frontend": "PASS" if match_at is not None else "FAIL",
            "provider_session_id": self.provider_session, "request_id": request_id,
            "connection_id_from_gateway_diagnostic": fields["connectionId"],
            "fixture_sent_at_ms": sent_at, "fixture_matching_ack_at_ms": match_at,
            "fixture_timeout_at_ms": deadline if match_at is None else None,
            "ignored_client_event_ids": rejected_ids,
        }

    def read_downlink(self):
        start, = self.by_type("gateway_to_relay", "response.started")
        response_id = start["payload"]["responseId"]
        turn_id = start["payload"]["turnId"]
        gateway = self.by_type("gateway_to_relay", "audio.delta")
        done, = self.by_type("gateway_to_relay", "audio.done")
        done_to_device, = self.by_type("relay_to_device", "audio.done")
        all_audio = [row["payload"] for row in [*gateway, done]]
        assert all((p["responseId"], p["turnId"]) == (response_id, turn_id) for p in all_audio)
        assert start["at_ms"] <= gateway[0]["at_ms"] <= gateway[-1]["at_ms"] < done["at_ms"]
        assert done_to_device["payload"] == done["payload"]
        provider = self.by_type("live_to_gateway", "session.output_audio.delta")
        assert [row["payload"]["delta"] for row in provider] == [p["audio"] for p in all_audio[:-1]]
        split = []
        for payload in all_audio[:-1]:
            assert payload["sampleRate"] == RATE
            value = payload["audio"]
            if len(value) <= AUDIO_B64_LIMIT:
                split.append(payload)
            else:
                for index, offset in enumerate(range(0, len(value), AUDIO_B64_LIMIT)):
                    split.append({**payload, "event_id": f'{payload["event_id"]}_{index}',
                                  "audio": value[offset:offset + AUDIO_B64_LIMIT]})
        assert split == [row["payload"] for row in self.by_type("relay_to_device", "audio.delta")]
        gateway_bytes = [len(pcm(row["payload"]["audio"])) for row in gateway]
        frames = tuple(pcm(chunk["audio"]) for chunk in split)
        assert gateway_bytes == [3840, 960] and [len(frame) for frame in frames] == [3072, 768, 960]
        for payload in [*split, done["payload"]]:
            self.trace.log("fixed_adapter", "relay_output_message", self.identity,
                           wire_payload=payload, binding="fixture task/turn/response association")
        return frames, gateway_bytes, response_id, turn_id

    def release(self, execution_id):
        assert execution_id == self.execution_id
        complete, = self.by_type("gateway_to_relay", "task.completed")
        task = complete["payload"]["task"]
        assert task["id"] == self.identity.task_id and task["status"] == "completed"
        assert task["sessionId"] == self.session_id
        self.trace.log("fixed_adapter", "backend_stub_completion_seen", self.identity,
                       execution_id=execution_id, fixture_at_ms=complete["at_ms"],
                       task_event=complete["payload"])
        commentary, = self.by_type("gateway_to_live", "session.commentary.append")
        assert task["result"] in commentary["payload"]["content"]
        self.trace.log("fixed_adapter", "commentary_sent", self.identity,
                       fixture_at_ms=commentary["at_ms"], wire_payload=commentary["payload"])
        self.summary = self.check_provider_receipt(commentary)
        frames, gateway_bytes, response_id, turn_id = self.read_downlink()
        assert turn_id == task["turnId"]
        self.summary.update({
            "gateway_delta_bytes": gateway_bytes, "device_chunk_bytes": [len(f) for f in frames],
            "uplink_frame_bytes": [len(f) for f in self.uplink], "response_id": response_id,
            "turn_id": turn_id, "gcp_session_id": self.session_id,
            "association": "single task and shared fixture turn; no wire-level commentary/audio join",
        })
        return Answer(task["result"], frames, execution_id)


def exercise(name, timeline, device_input):
    trace = Trace(f"fixed-wire:{name}")
    upstream = FixedWireUpstream(trace, timeline, device_input)
    task_row, = upstream.by_type("gateway_to_relay", "task.completed")
    task = task_row["payload"]["task"]
    identity = Identity(task["id"], "fixture-local-result", upstream.endpoint_id, "fixture-local-intent")
    link = InProcessLink(trace)
    relay = MacRelay(trace, link, upstream)
    tap = PcmCapture(trace, identity.endpoint_id)
    device = Device(trace, link, relay, identity.endpoint_id, tap)
    relay.endpoints[device.endpoint_id] = device
    link.connect(identity)
    device.send(Request(identity, upstream.uplink))
    relay.release(identity.task_id)
    device.play(identity.result_id)
    tap.close_window()
    expected_in = (BUNDLE / "fixtures/capture.s16le.pcm").read_bytes()
    expected_out = (BUNDLE / "fixtures/output.s16le.pcm").read_bytes()
    capture_rows = events(trace.rows, "capture", "pcm_frame")
    samples = [pcm(row["pcm_b64"]) for row in capture_rows]
    assert b"".join(upstream.uplink) == expected_in and b"".join(samples) == expected_out
    assert [len(segment) for segment in samples] == [3072, 768, 960]
    assert all(row["observed_endpoint"] == upstream.endpoint_id for row in capture_rows)
    first_ok = samples[0] == expected_out[:3072]
    last_ok = samples[-1] == expected_out[-960:]
    assert first_ok and last_ok and any(expected_out)
    write, = events(trace.rows, "conversation", "result_written")
    endpoint_ack, = events(trace.rows, "endpoint", "app_receipt")
    assert write["token"] == task["result"] and write["tick"] < endpoint_ack["tick"]
    assert [result.answer.token for result in relay.conversations[identity.endpoint_id]] == [task["result"]]
    assert upstream.summary["commentary_frontend"] == ("PASS" if name == "normal" else "FAIL")
    return trace.rows, {
        "case": name, "status": upstream.summary["commentary_frontend"],
        "source_commit": COMMIT, "gcp_version": VERSION,
        "task_completion": "fixture projection observed",
        "conversation_write": "local simulated conversation stored; live conversation export unobserved",
        "endpoint_application_receipt": "PASS (simulator extension)",
        "endpoint_capture": "PASS (simulation)", "actual_acoustic_playback": "UNVERIFIED",
        "endpoint": identity.endpoint_id, "captured_bytes": len(expected_out),
        "capture_sha256": sha256(b"".join(samples)).hexdigest(),
        "first_segment_match": first_ok, "last_segment_match": last_ok,
        **upstream.summary,
    }
