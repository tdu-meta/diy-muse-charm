"""Device simulator, in-process link, Mac Relay, and replaceable upstream port."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from typing import Optional, Protocol

from fixtures import ANSWERS, JOBS, PROMPTS, b64, marker


@dataclass(frozen=True)
class Identity:
    task_id: str
    result_id: str
    endpoint_id: str
    intent_id: str


@dataclass(frozen=True)
class Request:
    identity: Identity
    frames: tuple[bytes, ...]


@dataclass(frozen=True)
class Answer:
    token: str
    frames: tuple[bytes, ...]
    execution_id: Optional[str] = None


@dataclass(frozen=True)
class Result:
    identity: Identity
    answer: Answer


@dataclass(frozen=True)
class Receipt:
    identity: Identity
    execution_id: Optional[str]


class Trace:
    def __init__(self, case):
        self.case = case
        self.rows = []

    def log(self, source, event, identity=None, **data):
        tick = len(self.rows) + 1
        self.rows.append({
            "case": self.case, "tick": tick, "event_id": f"{self.case}:{tick}",
            "source": source, "event": event,
            **(asdict(identity) if identity else {}), **data,
        })
        return tick


class InProcessLink:
    """One simulated link. New sessions reset sequence; attempts survive recovery."""

    def __init__(self, trace):
        self.trace = trace
        self.session_number = 0
        self.session = None
        self.sequence = 0
        self.online = False
        self.attempts = Counter()

    def connect(self, identity=None):
        if self.online:
            raise RuntimeError("link already online")
        self.session_number += 1
        self.session = f"s{self.session_number}"
        self.sequence = 0
        self.online = True
        self.trace.log("transport", "connect", identity, session=self.session)

    def disconnect(self, identity):
        if not self.online:
            raise RuntimeError("link already offline")
        self.trace.log("transport", "disconnect", identity, session=self.session,
                       last_seq=self.sequence)
        self.online = False

    def send(self, kind, payload, receiver, **data):
        key = (kind, payload.identity)
        self.attempts[key] += 1
        if self.online:
            self.sequence += 1
        stamp = {
            "session": self.session, "seq": self.sequence if self.online else None,
            "attempt": self.attempts[key],
        }
        self.trace.log("transport", kind, payload.identity, **stamp,
                       delivered=self.online, **data)
        if self.online:
            receiver(payload, stamp)


class Upstream(Protocol):
    def decode(self, frames: tuple[bytes, ...]) -> tuple[str, str]: ...
    def reply(self, prompt_key: str) -> Optional[Answer]: ...
    def start(self, identity: Identity, prompt_key: str, utterance: str) -> str: ...
    def release(self, execution_id: str) -> Answer: ...


class FakeUpstream:
    """Deterministic jobs with explicit release and an independent effect ledger."""

    def __init__(self, trace):
        self.trace = trace
        self.by_pcm = {marker(key): key for key in PROMPTS}
        self.pending = {}
        self.effects = {}
        self.execution_number = 0

    def decode(self, frames):
        key = self.by_pcm[frames]
        return key, PROMPTS[key]

    def reply(self, prompt_key):
        token = ANSWERS.get(prompt_key)
        return Answer(token, marker(token)) if token is not None else None

    def start(self, identity, prompt_key, utterance):
        if prompt_key not in JOBS:
            raise ValueError("not a delegated fixture")
        self.execution_number += 1
        execution_id = f"exec-{self.execution_number}"
        self.pending[execution_id] = (identity, prompt_key)
        self.trace.log("upstream", "execution_started", identity,
                       execution_id=execution_id, original_utterance=utterance,
                       prompt_key=prompt_key)
        return execution_id

    def release(self, execution_id):
        identity, prompt_key = self.pending.pop(execution_id)
        self.trace.log("upstream", "gate_released", identity, execution_id=execution_id)
        token = JOBS[prompt_key]
        if identity.intent_id in self.effects:
            self.trace.log("upstream", "effect_suppressed", identity,
                           execution_id=execution_id,
                           effect_id=self.effects[identity.intent_id][0])
        else:
            effect_id = f"effect-{len(self.effects) + 1}"
            self.effects[identity.intent_id] = (effect_id, token)
            self.trace.log("upstream", "effect_committed", identity,
                           execution_id=execution_id, effect_id=effect_id)
        self.trace.log("upstream", "execution_done", identity, execution_id=execution_id,
                       token=token)
        return Answer(token, marker(token), execution_id)


@dataclass
class TaskState:
    request: Request
    execution_id: Optional[str] = None
    result: Optional[Result] = None
    acknowledged: bool = False


class MacRelay:
    def __init__(self, trace, link, upstream: Upstream):
        self.trace = trace
        self.link = link
        self.upstream = upstream
        self.tasks = {}
        self.endpoints = {}
        self.conversations = defaultdict(list)

    def receive(self, request, stamp):
        key = request.identity.task_id
        if key in self.tasks:
            state = self.tasks[key]
            if state.request != request:
                self.trace.log("relay", "request_conflict", request.identity, **stamp)
                raise ValueError("task ID reused with different request")
            self.trace.log("relay", "request_deduplicated", request.identity, **stamp,
                           execution_id=state.execution_id)
            self.flush(key)
            return
        prompt_key, utterance = self.upstream.decode(request.frames)
        self.trace.log("relay", "request_decoded", request.identity, **stamp,
                       original_utterance=utterance, prompt_key=prompt_key)
        state = TaskState(request)
        self.tasks[key] = state
        answer = self.upstream.reply(prompt_key)
        if answer is None:
            state.execution_id = self.upstream.start(request.identity, prompt_key, utterance)
        else:
            state.result = Result(request.identity, answer)
            self.flush(key)

    def release(self, task_id):
        state = self.tasks[task_id]
        if state.execution_id is None or state.result is not None:
            raise ValueError("task has no unopened completion gate")
        answer = self.upstream.release(state.execution_id)
        state.result = Result(state.request.identity, answer)
        self.conversations[state.request.identity.endpoint_id].append(state.result)
        self.trace.log("conversation", "result_written", state.request.identity,
                       execution_id=answer.execution_id, token=answer.token)
        self.flush(task_id)

    def flush(self, task_id):
        state = self.tasks[task_id]
        if state.result is None or state.acknowledged:
            return
        identity = state.result.identity
        self.link.send("result_send", state.result, self.endpoints[identity.endpoint_id].receive,
                       frames_pcm_b64=[b64(frame) for frame in state.result.answer.frames],
                       execution_id=state.execution_id)

    def accept_receipt(self, receipt, stamp):
        state = self.tasks[receipt.identity.task_id]
        if (state.result is None or state.result.identity != receipt.identity
                or state.execution_id != receipt.execution_id):
            raise ValueError("receipt does not match the result in the outbox")
        if not state.acknowledged:
            state.acknowledged = True
            self.trace.log("relay", "receipt_recorded", receipt.identity, **stamp,
                           execution_id=receipt.execution_id)


class PcmCapture:
    """Independent capture at an endpoint's simulated output buffer."""

    def __init__(self, trace, endpoint_id, available=True):
        self.trace = trace
        self.endpoint_id = endpoint_id
        self.available = available
        self.streams = 0

    def observe(self, slot, actual, frames, execution_id):
        if not self.available:
            return
        self.streams += 1
        info = {
            "observed_endpoint": self.endpoint_id,
            "intended_result_id": slot.result_id,
            "stream": f"{self.endpoint_id}:{self.streams}",
            "execution_id": execution_id,
        }
        self.trace.log("capture", "capture_open", actual, **info)
        sample_offset = 0
        for index, frame in enumerate(frames):
            self.trace.log("capture", "pcm_frame", actual, **info,
                           frame_index=index, sample_offset=sample_offset, pcm_b64=b64(frame))
            sample_offset += len(frame) // 2
        self.trace.log("capture", "capture_close", actual, **info,
                       observed_samples=sample_offset)

    def close_window(self):
        self.trace.log("capture", "capture_window_closed",
                       observed_endpoint=self.endpoint_id, available=self.available,
                       reason="output buffer tap active" if self.available else "capture tap disabled")


class Device:
    def __init__(self, trace, link, relay, endpoint_id, capture):
        self.trace = trace
        self.link = link
        self.relay = relay
        self.endpoint_id = endpoint_id
        self.capture = capture
        self.inbox = {}
        self.queue = {}
        self.sent_receipts = set()
        self.ack_held = False

    def send(self, request):
        self.link.send("request_send", request, self.relay.receive,
                       frames_pcm_b64=[b64(frame) for frame in request.frames])

    def receive(self, result, stamp):
        identity = result.identity
        key = identity.result_id
        if identity.endpoint_id != self.endpoint_id:
            raise ValueError("result addressed to another endpoint")
        if key in self.inbox:
            if self.inbox[key] != result:
                raise ValueError("conflicting result replay")
            self.trace.log("endpoint", "result_deduplicated", identity,
                           execution_id=result.answer.execution_id, **stamp)
        else:
            self.inbox[key] = result
            self.queue[key] = result
            self.trace.log("endpoint", "result_buffered", identity,
                           execution_id=result.answer.execution_id, **stamp)
        if self.ack_held:
            self.trace.log("endpoint", "receipt_withheld", identity,
                           execution_id=result.answer.execution_id, **stamp)
        else:
            receipt = Receipt(identity, result.answer.execution_id)
            if key not in self.sent_receipts:
                self.sent_receipts.add(key)
                self.trace.log("endpoint", "app_receipt", identity, **stamp,
                               execution_id=receipt.execution_id, issuer_endpoint=self.endpoint_id)
            self.link.send("receipt_send", receipt, self.relay.accept_receipt,
                           execution_id=receipt.execution_id, issuer_endpoint=self.endpoint_id)

    def play(self, result_id, *, stale=None, silent=False, truncate=False, output=None):
        intended = self.queue.pop(result_id)
        actual = stale if stale is not None else intended
        frames = actual.answer.frames
        if silent:
            frames = tuple(bytes(len(frame)) for frame in frames)
        if truncate:
            frames = frames[:-1]
        player = output if output is not None else self
        player.render(intended.identity, actual, frames)

    def render(self, slot, actual, frames):
        self.trace.log("endpoint", "render_requested", actual.identity,
                       intended_result_id=slot.result_id, output_endpoint=self.endpoint_id,
                       execution_id=actual.answer.execution_id)
        output = bytearray()
        boundaries = [0]
        for frame in frames:
            output.extend(frame)
            boundaries.append(len(output))
        observed = tuple(bytes(output[start:end])
                         for start, end in zip(boundaries, boundaries[1:]))
        self.capture.observe(slot, actual.identity, observed, actual.answer.execution_id)
