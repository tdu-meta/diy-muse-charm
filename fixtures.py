"""Deterministic, non-musical signed 16-bit little-endian PCM markers."""

from base64 import b64encode
from struct import pack

# Keep the speech samples and result tokens exact. See references/protocol.md for English glosses.
PROMPTS = {
    "color": "请用两个字回答，红色加蓝色通常是什么颜色？",
    "followup": "五加二是多少？",
    "a17": "后台查验收表 A17 的色号，查完告诉我。",
    "previous": "后台查上一条验收色号，查完告诉我。",
}

SAMPLE_RATE = 16000
SAMPLES_PER_FRAME = 32
FRAME_COUNT = 3
MARKERS = {
    "color": 1,
    "followup": 2,
    "a17": 3,
    "previous": 4,
    "紫色": 17,
    "七": 21,
    "青竹-73": 31,
    "松石-19": 43,
}
ANSWERS = {"color": "紫色", "followup": "七"}
JOBS = {"a17": "青竹-73", "previous": "松石-19"}


def marker(name):
    seed = MARKERS[name]
    samples = [(seed * (11 + i) + 17 * i * i) % 4093 - 2046
               for i in range(SAMPLES_PER_FRAME * FRAME_COUNT)]
    return tuple(
        pack(f"<{SAMPLES_PER_FRAME}h", *samples[offset:offset + SAMPLES_PER_FRAME])
        for offset in range(0, len(samples), SAMPLES_PER_FRAME)
    )


def b64(data):
    return b64encode(data).decode("ascii")
