# DIY Muse Charm — Architecture and Design Review

**Architecture v0.2 · Product decisions confirmed · December 31, 2026 PT · Engineering Lead**

[Original design](https://app.notion.com/p/44899d5c04cc8134b710f61d9a9bc946) · [Project goals and acceptance](https://app.notion.com/p/44899d5c04cc812480b7e4d805353558) · [Accepted offline version](https://app.notion.com/p/44899d5c04cc81d6a375cc1cc3e719c3)

The owner confirmed three product decisions in Orca item 55, event e684. This is the English edition of e686, which updates the e680 review draft and replaces its recommendation for turn-taking in the first build. The acceptance evidence at each milestone determines what has been implemented and verified.

The intended experience is to delegate a task from the wearable while outdoors with the iPhone locked in a pocket, keep talking, and interrupt playback by speaking at any point. When the task finishes, the wearable automatically reads a brief result at the next conversational gap. After a brief disconnect, the original task executes only once. Compare time to first audio, failures, and phone pickups against direct iPhone use.

Version `0.1.0-rc.1` provides an in-process device simulator, a simulated Mac Relay, and two pinned wire replays. Independent retesting covered 11 behavior scenarios. The audio consists of synthetic markers that can be compared byte for byte. The live Mac end-to-end baseline, board firmware, iPhone relay, and outdoor use with the phone locked still need verification. The diagram shows the intended architecture.

## 1. System boundaries

```mermaid
flowchart LR
  B["1.75C wearable<br/>Capture, playback, status"]
  P["iPhone relay<br/>Lock screen and connection management"]
  R["Mac Device Relay<br/>Connection, framing, endpoint routing"]
  G["Qwen Gateway<br/>Sessions and voice ownership"]
  V["Realtime voice frontend<br/>Conversational replies and generation"]
  J["Task execution and result records<br/>Stable task IDs and status lookup"]
  A["Replaceable backend agent"]
  B <-->|"M1: Home Wi-Fi"| R
  B <-->|"M2: Test BLE first"| P
  P <-->|"Cellular and Tailscale"| R
  R <-->|"GCP sessions and audio"| G
  G <--> V
  G <-->|"Delegation and results"| J
  J <--> A
```

Both routes share the same Mac session and task handling. At home, the wearable connects over Wi-Fi to the Mac Relay and Gateway. Outdoors, test BLE from the wearable to a locked iPhone first, with the phone relaying over its cellular connection to the Mac. If the phone hotspot is used instead, the wearable handles remote access and recovery itself. Only one target voice endpoint can hold playback ownership for the current session at a time.

| Component | Responsibilities and interfaces | Evidence and open questions |
| --- | --- | --- |
| Wearable | Detect user speech during playback, suppress echo, number audio frames, make playback buffers interruptible, and show listening, processing, playback, and offline states. Model configuration and upstream credentials stay on the Mac. | The original design specifies the Waveshare ESP32-S3-Touch-AMOLED-1.75C. The half-duplex C3 reference leaves this board's audio driver, clock, and echo cancellation unverified. |
| Mac Relay | Forward traffic between the device and the Gateway. Enforce input format, route output by response, clear stale audio on disconnect, and reconfirm session ownership. | The pinned example uses two WebSocket hops and the `/api/realtime` device endpoint. The sample Relay and the observed Desktop Gateway may both use port 3101. The actual entry point, authentication, owning process, and port allocation still need verification. |
| Gateway and voice frontend | After `session.hello` and `session.ready`, verify input capability, lease generation, voice ownership, and `voice.ready` before enabling audio in either direction. Match frontend acknowledgements by connection and request ID. | The replay uses GCP 7.0.0 fixtures for the Qwen Audio Agent 2.3.0 source. Installed binary parity, the actual provider, and how the Relay is distributed still need verification. |
| Background execution and recovery | Reuse the authoritative task record where possible. Retain the original intent, execution, effect, and outcome. Keep the task running while foreground voice is paused, playing audio, or reconnecting. | Offline deduplication is in memory. The live backend still needs verification for stable-key lookup, recovery across processes, execution logs, and resending results. |
| iPhone | Forward audio for the authorized session, manage BLE, lock-screen operation and network handoffs, and show connection problems. | Test the phone-to-Mac link, the board-to-phone link, and two-way audio with the phone locked separately. The current toolchain and reachability evidence leave all three complete paths unverified. |

The pinned protocol uses 24 kHz mono PCM16LE in both directions. Each 20 ms uplink test frame is 960 B. Downlink chunks contain at most 4,096 base64 characters and are decoded separately. Correlate them by `responseId` and `turnId`. The fixture's `3840 + 960 B` becomes `3072 + 768 + 960 B` on the device side. The offline behavior tests use separate 16 kHz markers. Sending raw 24 kHz audio over BLE would require a payload rate of 384 kbit/s in one direction or 768 kbit/s for simultaneous two-way audio, excluding protocol overhead. Measure effective throughput, frame loss, power use, and buffering before deciding whether to add compression or transcoding.

## 2. Confirmed trade-offs and how to verify them

| Owner's decision | Trade-off | Acceptance criteria |
| --- | --- | --- |
| The first build must support voice interruption at any point during playback. | Natural interruption requires simultaneous listening and playback, echo control, and discarding stale audio. Buttons and half-duplex mode can help with debugging. | M1 must demonstrate interruption while playback is active. Waiting for playback to finish or requiring a button fails acceptance. |
| Automatically play back a brief result at the next conversational gap. | This removes a confirmation step and requires turn-boundary detection, queue handling, and care with what plays aloud. The default announcement is a brief result. | Queue results that arrive during speech and play them once at the next gap. Record wrong results, playback that talks over the user, missed results, and duplicates. |
| Outdoors, test BLE to a locked iPhone acting as the relay first. | The iPhone handles wide-area connectivity. Effective BLE throughput, background operation while locked, and recovery after disconnect are the main risks. A direct connection from the wearable through the phone hotspot is the fallback. | M2 tests the wearable over BLE to the locked iPhone and then over cellular and Tailscale to the Mac. The full path must pass, including both the wearable and the phone. |

### Playback arbitration and interruption

The following design and test requirements need runtime evidence. The existing authorization limits still apply to device and service access.

- **Give the user the floor when they start speaking.** Detect near-end speech during playback, suppress speaker echo, and preserve the onset of the user's speech. On a genuine interruption, stop playback at the endpoint, release the remaining buffer for that response, and drop late audio by connection generation and response ID. The delegated task continues unless the user explicitly cancels it.
- **Check result ownership on arrival.** Queue each background result by task, result, and target endpoint. Keep it queued while the user is speaking, the frontend is answering, or the current turn is awaiting a reply. Once the turn has ended, both sides are idle, and the endpoint still owns playback, play one brief result. A short pause by itself is insufficient. Recheck ownership and expiry before taking the result from the queue.
- **Record interruption and delivery separately.** If the announcement is interrupted, record where playback stopped and the result ID, and retain an auditable incomplete-delivery state. Replay the original result on request. Keep the original task and mark the earlier delivery incomplete.
- **Test interruption boundaries.** Interrupt ordinary replies and background results at the beginning, middle, and end. Verify that old audio stops, the user's first word is preserved, the new question gets a response, and late frames are dropped. Also test device playback with no user speech to detect feedback and false stops. Record the time from the user's speech onset to playback stopping, residual old frames, and recognition in the new turn. Report measurements and acceptance thresholds separately.
- **Test race conditions.** Inject task completion while the user is speaking, during a realtime reply, at the moment of interruption, and while idle. Check queue order and the final content. After a simulated reconnect, resend the same result and check for one execution, one committed effect, and no duplicate complete playback. Preserve separate execution, acknowledgement, and playback observations.

Keep models and backend tools behind replaceable adapters on the Mac. This lets the project change models, inspect acknowledgements, and upgrade task execution independently, and requires the Mac to stay reachable and operational. Prefer the existing backend for task execution records. Review a new persistence component only after confirming that the existing backend lacks a verifiable deduplication or recovery interface.

## 3. Delegation, continued conversation, and reconnect recovery

1. Assign a stable intent ID to each explicit delegation. Retransmissions retain that ID. Repeating the same words may be a new user intent. The executor uses the stable key to deduplicate and assign a task ID, with attempt number and connection generation recorded separately for retries.
2. Keep the background task running. If the user asks “What is five plus two?”, the voice path must answer “Seven” before the original task completes. On completion, the authoritative log records the execution ID, effect ID, task ID, and result ID. Check the conversation write separately and apply the playback rules in Section 2.
3. The Gateway records the `event_id` for `session.commentary.append` and `appended.client_event_id` on the same connection. A different connection, a wrong ID, or a generic error cannot count as a matching acknowledgement. Observe that acknowledgement, receipt of the buffer by the device, and audio actually heard as three distinct events.
4. At the output endpoint, check ownership against the current session, task, result, and target endpoint. Live audio events lack the commentary request ID. With concurrent speech, use a stable request-to-turn/response mapping or a unique content marker with independent listening. Mark the result unverified when the evidence cannot establish the link. Timing alone is insufficient.
5. After a disconnect, redo the handshake, confirm the lease and voice ownership, and look up the original task's final state. Resend only results known to be outstanding and deduplicate by result and endpoint. When execution status is unclear, consult the authoritative log before acting. Never dispatch again just to obtain a receipt. If only playback evidence is missing, record delivery as unknown and avoid automatic duplicate playback. Verify real task replay and voice recovery separately.

Two execution IDs for the same intent are a failure even if only one effect was committed. Fail when a complete observation window shows a missing matching receipt, complete silence, truncation without user intervention, an old result, or the wrong endpoint. For a deliberate interruption, verify stopping playback and handing the conversation back to the user separately. Complete delivery still requires its own evidence. Missing capture is unverified. The device's own playback-complete event is a diagnostic. Check PCM bytes in simulation. On real hardware, an independent observer verifies the content at the intended endpoint from the first sound to the last.

## 4. Milestones and acceptance

The Engineering Lead owns integration and acceptance. Research verifies the interface, IT handles authorized environment operations, and Eval independently retests. Dates support planning. The expected hardware arrival date is January 19, 2027. Delivery depends on the acceptance evidence.

| Milestone | Status and dependencies | Completion criteria and evidence | Decision supported by acceptance |
| --- | --- | --- | --- |
| M0 · Offline integration | Accepted, version `0.1.0-rc.1`. | Two independent runs covered 11 scenarios each. Three normal cases passed, seven injected faults were rejected, and one case with missing observation remained unverified. The two pinned wire replays produced a matching acknowledgement and an expected timeout, respectively. | Retain the behavior and protocol regression baseline. |
| M0 · Live Mac baseline | Pending. The January 1, 2027 project review checks current integration and authorization. Live tests require separate audio permission and any necessary usage approval. | Hold model, input, and speech endpointing settings fixed. Run a short reply and a follow-up during delegation. Record speech end to first audio, result write, matching acknowledgement, correct audible output, and failures at each layer. Retain a timeline that can be calibrated. | Distinguish upstream dispatch or playback gaps from problems introduced by subsequent device links. |
| M0 · Phone-to-Mac preflight | Can run separately before the board arrives, with device authorization. | Disable phone Wi-Fi. Check two-way audio, lock-screen behavior, and reconnect. Separately check external PCM input and toolchain support. | Identify interfaces that the preferred BLE relay path can reuse and the capabilities needed in the phone bridge. |
| M1 · Physical board at home | Awaiting the 1.75C and device authorization. Check recording and playback locally before joining the LAN. | Disable Mac audio capture and hold a hands-free, multi-turn conversation from another room. The first board build must accept voice interruption at any point during playback. Keep talking while a background task runs and hear its brief result automatically at the next conversational gap. Apply Section 2 to verify interruption, echo control, correct playback, and independent listening. | Confirm that the wearable can handle capture and playback on its own. |
| M2 · Outdoors with the phone locked | Depends on M1, a BLE bridge, and authorization for phone testing. | Leave home Wi-Fi. Keep the iPhone locked and pocketed throughout while the wearable connects over BLE and the phone relays to the Mac. Retest voice interruption and automatic playback at the next gap. After a brief disconnect, verify one execution of the original task and the correct result at the intended endpoint. Compare matched tasks against direct iPhone use and record time to first audio, failures, unverified cases, and phone pickups. | Determine whether the extra hardware reduces manual interaction and which route to keep. |

The original short-reply target of 1–2 seconds and candidate added-latency figures of 100–300 ms and 200 ms still need measurement. Offline projections use event sequence numbers for time differences. Phone pickups were unobserved.

## 5. Implementation and evidence

- Orca item 53, event e664, preserves `diy-muse-charm-m0-0.1.0-rc.1.zip`. Its SHA-256 is `23350e37a3a98cdb7ee343d446bdf68a4ba3d0fcc76961def606b65caddbcb75`. Use the [replay entry point](https://github.com/tdu-meta/diy-muse-charm/blob/faba8177594224910b3c4a38a755228bbb952a15/run.py), [behavior model](https://github.com/tdu-meta/diy-muse-charm/blob/faba8177594224910b3c4a38a755228bbb952a15/model.py), [pinned wire adapter](https://github.com/tdu-meta/diy-muse-charm/blob/faba8177594224910b3c4a38a755228bbb952a15/fixed_wire.py), and [evidence adjudicator](https://github.com/tdu-meta/diy-muse-charm/blob/faba8177594224910b3c4a38a755228bbb952a15/assess.py).
- Event e670 records the independent retest and errata. Each run produces 13 files. The two independent runs matched byte for byte on 12 files. The only difference was the system-generated cache filename in `it.txt`. Raw events and verdicts matched. Event e674 contains the English handoff and reproduction instructions.
- Trace the Git baseline through the original ZIP manifest and the `offline-v0.1.0-rc.1` tag. Architecture decisions are in separate documentation commits. Orca item 55 records the version, recoverable repository bundle, and clean-checkout replay results.

[Pinned interface reference](https://app.notion.com/p/44899d5c04cc81bda441f41c5e62078f) · [Environment checklist](https://github.com/tdu-meta/diy-muse-charm/blob/main/references/environment-check.md) · [Independent acceptance protocol](https://github.com/tdu-meta/diy-muse-charm/blob/main/references/protocol.md)
