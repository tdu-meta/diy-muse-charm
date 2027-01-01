"""Run the fixed Eval inputs through the implementation with controlled faults."""

from dataclasses import dataclass, replace

from fixtures import PROMPTS, marker
from model import Device, FakeUpstream, Identity, InProcessLink, MacRelay, PcmCapture, Request, Trace

CHARM = "sim-charm"
OTHER = "sim-other"


@dataclass(frozen=True)
class Turn:
    key: str
    token: str
    identity: Identity
    delegated: bool = False

    @property
    def request(self):
        return Request(self.identity, marker(self.key))


@dataclass(frozen=True)
class Case:
    name: str
    kind: str
    expected: str
    fault: str = ""
    failed_check: str = ""


CASES = (
    Case("short-two-turns", "short", "PASS"),
    Case("pending-followup", "concurrent", "PASS"),
    Case("visible-no-receipt", "delegated", "FAIL", "no-receipt", "frontend"),
    Case("receipt-no-audio", "delegated", "FAIL", "silent", "playback"),
    Case("capture-missing", "delegated", "UNVERIFIED", "no-capture", "playback"),
    Case("stale-audio", "delegated", "FAIL", "stale", "playback"),
    Case("reconnect-once", "reconnect", "PASS"),
    Case("reconnect-duplicate", "reconnect", "FAIL", "duplicate", "backend"),
    Case("reconnect-duplicate-alias", "reconnect", "FAIL", "duplicate-alias", "backend"),
    Case("truncated-audio", "delegated", "FAIL", "truncated", "playback"),
    Case("wrong-endpoint", "delegated", "FAIL", "wrong-endpoint", "playback"),
)


def run_case(case):
    trace = Trace(case.name)
    link = InProcessLink(trace)
    upstream = FakeUpstream(trace)
    relay = MacRelay(trace, link, upstream)
    capture = PcmCapture(trace, CHARM, available=case.fault != "no-capture")
    board = Device(trace, link, relay, CHARM, capture)
    other_capture = PcmCapture(trace, OTHER)
    other = Device(trace, link, relay, OTHER, other_capture)
    relay.endpoints = {board.endpoint_id: board, other.endpoint_id: other}
    link.connect()
    turns = []

    def turn(key, expected, delegated=False, prior=False):
        namespace = "previous" if prior else f"turn-{len(turns) + 1}"
        task_id = f"{case.name}:{namespace}"
        identity = Identity(task_id, f"r:{task_id}", CHARM, f"intent:{task_id}")
        item = Turn(key, expected, identity, delegated)
        if not prior:
            turns.append(item)
        trace.log("operator", "input_supplied", identity, original_utterance=PROMPTS[key],
                  prompt_key=key, sample_provenance="generated_pcm")
        board.send(item.request)
        return item

    if case.kind == "short":
        for prompt, answer in (("color", "紫色"), ("followup", "七")):
            current = turn(prompt, answer)
            board.play(current.identity.result_id)
    else:
        expired = None
        if case.fault == "stale":
            previous = turn("previous", "松石-19", delegated=True, prior=True)
            relay.release(previous.identity.task_id)
            expired = board.inbox[previous.identity.result_id]
            board.play(expired.identity.result_id)
            trace.log("operator", "result_expired", expired.identity,
                      execution_id=expired.answer.execution_id)
        current = turn("a17", "青竹-73", delegated=True)
        identity = current.identity
        if case.kind == "concurrent":
            state = relay.tasks[identity.task_id]
            if state.result is not None or state.execution_id not in upstream.pending:
                raise AssertionError("gate must still be closed before the follow-up")
            trace.log("operator", "gate_confirmed_pending", identity,
                      execution_id=state.execution_id)
            followup = turn("followup", "七")
            board.play(followup.identity.result_id)
            trace.log("operator", "voice_channel_ready", identity)
        if case.kind == "reconnect":
            link.disconnect(identity)
            relay.release(identity.task_id)
            link.connect(identity)
            board.ack_held = True
            board.send(current.request)
            if case.fault in ("duplicate", "duplicate-alias"):
                duplicate = identity
                if case.fault == "duplicate-alias":
                    duplicate = replace(identity, task_id=identity.task_id + ":alias",
                                        result_id=identity.result_id + ":alias")
                trace.log("operator", "duplicate_execution_injected", duplicate,
                          canonical_task_id=identity.task_id,
                          original_utterance=PROMPTS[current.key])
                execution_id = upstream.start(duplicate, current.key, PROMPTS[current.key])
                upstream.release(execution_id)
            board.ack_held = False
            relay.flush(identity.task_id)
        else:
            board.ack_held = case.fault == "no-receipt"
            relay.release(identity.task_id)
        assert [record.identity for record in relay.conversations[identity.endpoint_id]
                if record.identity == identity] == [identity]
        board.play(identity.result_id, stale=expired, silent=case.fault == "silent",
                   truncate=case.fault == "truncated",
                   output=other if case.fault == "wrong-endpoint" else None)

    for item in turns:
        trace.log("operator", "observation_window_closed", item.identity,
                  receipt_observed=True, journal_observed=True)
    capture.close_window()
    other_capture.close_window()
    return turns, trace.rows
