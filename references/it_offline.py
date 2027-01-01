"""Offline reference test for DIY Muse Charm M0. Standard library only."""

from dataclasses import dataclass
from struct import pack, unpack
from unittest import TestCase, main


@dataclass
class MockJob:
    result: str = ""
    received: bool = False
    played: bool = False


class MockRelay:
    def __init__(self):
        self.jobs = {}
        self.executions = 0
        self.trace = []

    def submit(self, task_id, *, drop_ack=False):
        if task_id not in self.jobs:
            self.jobs[task_id] = MockJob()
            self.executions += 1
            self.trace.append(("accepted", task_id))
        if drop_ack:
            raise ConnectionError("injected disconnect before acceptance acknowledgement")
        return task_id

    def complete(self, task_id, result):
        self.jobs[task_id].result = result
        self.trace.append(("backend_complete", task_id))

    def deliver(self, task_id):
        job = self.jobs[task_id]
        if not job.result:
            raise RuntimeError("result unavailable")
        if not job.received:
            job.received = True
            self.trace.append(("relay_received", task_id))
        return job.result

    def play(self, task_id):
        job = self.jobs[task_id]
        if not job.received:
            raise RuntimeError("result has not reached the device")
        if not job.played:
            job.played = True
            self.trace.append(("device_played", task_id))

    @staticmethod
    def audio_round_trip(frame):
        # Local deterministic PCM stand-in. This is not Qwen's wire format.
        values = unpack("<4h", frame)
        return pack("<4h", *values)


class OfflineM0Test(TestCase):
    def setUp(self):
        self.relay = MockRelay()

    def test_generated_audio_bytes_round_trip(self):
        frame = pack("<4h", -1200, 0, 1200, 0)
        self.assertEqual(self.relay.audio_round_trip(frame), frame)

    def test_duplicate_submit_after_ack_loss_executes_once(self):
        with self.assertRaises(ConnectionError):
            self.relay.submit("job-1", drop_ack=True)
        self.relay.submit("job-1")
        self.relay.submit("job-1")
        self.assertEqual(self.relay.executions, 1)

    def test_new_voice_frame_while_job_is_pending(self):
        self.relay.submit("job-1")
        frame = pack("<4h", 3, 0, -3, 0)
        self.assertEqual(self.relay.audio_round_trip(frame), frame)
        with self.assertRaises(RuntimeError):
            self.relay.deliver("job-1")
        self.relay.complete("job-1", "fixture result")
        self.assertEqual(self.relay.deliver("job-1"), "fixture result")

    def test_backend_received_and_played_are_separate(self):
        self.relay.submit("job-1")
        self.relay.complete("job-1", "fixture result")
        with self.assertRaises(RuntimeError):
            self.relay.play("job-1")
        self.relay.deliver("job-1")
        self.relay.deliver("job-1")  # Replayed result after a reconnect.
        self.relay.play("job-1")
        self.relay.play("job-1")
        self.assertEqual(self.relay.trace, [
            ("accepted", "job-1"),
            ("backend_complete", "job-1"),
            ("relay_received", "job-1"),
            ("device_played", "job-1"),
        ])


if __name__ == "__main__":
    main(verbosity=2)
