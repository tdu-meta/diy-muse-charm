# DIY Muse Charm

The accepted M0 offline integration is version `0.1.0-rc.1`. The simulated device and Mac Relay use an in-process transport to exercise multi-turn conversations, background delegation, endpoint acknowledgements, and reconnect deduplication. Separate pinned fixtures replay Qwen Audio Agent 2.3.0 / GCP 7.0.0 audio framing and voice frontend acknowledgements.

- [Architecture v0.2, confirmed trade-offs, and M0–M2 acceptance criteria](docs/ARCHITECTURE.md) documents the decisions in Orca item 55, event e684, and the design and test requirements in e686.
- [Replay entry point](run.py) · [Network-denied sandbox](sandbox.sb) · [Independent acceptance protocol and fixture glossary](references/protocol.md) · [Frozen integration replay summary](evidence/run-a/summary.json)

## Offline replay

Run these commands from the repository root. The replay uses the macOS Python 3.9 standard library and requires `sandbox-exec`. It writes fresh results to a temporary directory outside the checkout.

```sh
replay_root="$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/diy-muse-charm-replay.XXXXXXXX")"
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py "$replay_root/run-a" --require-network-denial
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py "$replay_root/run-b" --require-network-denial
/usr/bin/cmp "$replay_root/run-a/events.jsonl" "$replay_root/run-b/events.jsonl"
/usr/bin/cmp "$replay_root/run-a/verdicts.json" "$replay_root/run-b/verdicts.json"
/usr/bin/cmp "$replay_root/run-a/wire-verdicts.json" "$replay_root/run-b/wire-verdicts.json"
```

Each run covers 11 integration scenarios, 13 evaluated turns, and 326 events. The expected verdicts are 3 PASS, 7 expected FAIL, and 1 UNVERIFIED. The normal wire replay receives a matching acknowledgement. The missing-acknowledgement replay reaches its fixture timeout. Both capture 4,800 bytes of synthetic PCM.

## Version and replay errata

The tag `offline-v0.1.0-rc.1` points to `faba8177594224910b3c4a38a755228bbb952a15`. The tag preserves the accepted ZIP from Orca item 53, event e664, as it was imported into Git. Its manifest applies to the tagged snapshot. Later commits on `main` record the architecture review and confirmed v0.2 decisions.

```sh
git show offline-v0.1.0-rc.1:MANIFEST.json
git show offline-v0.1.0-rc.1:README.md
```

Orca item 53, event e670, corrects the file count in the frozen README. Each replay produces **13 files**. Eval's two independent runs matched byte for byte on 12 files. The only difference was a random cache filename in an xcrun sandbox write-denial warning in `it.txt`. Projected time differences are measured in event ticks. Phone pickups were unobserved, and zero is a placeholder. The behavior suite checks for a missing receipt when the observation window closes. The wire fixture also exercises a timed acknowledgement timeout.

## Milestones and acceptance scope

- **M0.** The offline integration has passed acceptance. The live Mac Gateway, Relay, frontend acknowledgements, and latency baseline still need verification.
- **M1.** The first 1.75C board build must allow the user to interrupt by voice at any point during playback. It must also deliver a brief background result automatically at the next conversational gap. Physical-board acceptance must check interruption, preservation of the first word, echo control, and playback arbitration.
- **M2.** Test the wearable over BLE to a locked iPhone that relays to the Mac first. A phone hotspot with the wearable connecting directly to the Mac is the fallback. Retest voice interruption, automatic playback, and reconnect recovery, then compare measured time to first audio and phone pickups against direct iPhone use.

The three decisions in Orca item 55 are acceptance requirements. Their physical-device evidence remains pending.
