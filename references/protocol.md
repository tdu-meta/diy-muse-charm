# DIY Muse Charm — Independent acceptance protocol v1

Intent — With the iPhone locked in a pocket, use the 1.75C to converse, delegate, hear the right result and recover from a connection loss without duplicate execution. Orca item 52 · [Project design](https://app.notion.com/p/44899d5c04cc8134b710f61d9a9bc946)

## Evidence and decisions

Assign one case ID and one immutable task ID before dispatch. Short answers use a turn ID in the same field. Preserve the task ID across reconnects. Join backend, conversation, frontend and audio evidence on task ID and result ID, and record endpoint, session, sequence and transmission attempt separately. Dedupe copies of the same record using the event or execution ID. Two distinct starts for the same user intent are a failure, even when they have different task IDs. The test observer retains the mapping from the original utterance and intent to both IDs.

| Checkpoint | Independently inspect |
| --- | --- |
| Backend complete | Durable terminal record with the expected result and execution ID. Count starts and committed effects in the authoritative backend journal from dispatch through replay. |
| Result in conversation | Conversation extract with task/result IDs and expected text. Track this separately. |
| Frontend receipt | Positive application-level acknowledgement by the intended endpoint for the same result. A transport acknowledgement, send log or timeline entry provides insufficient evidence for this checkpoint. |
| Actual playback | Observer record or synchronized near-device recording from the selected endpoint with the unique expected words audible and intelligible through completion. Decoder and player logs are diagnostics. Record first audible speech, result completion and any incorrect or duplicate result. |

**PASS** requires all applicable evidence, the right result and endpoint, and each case's additional constraints. **FAIL** requires a direct contradictory observation or a closed, adequately observed interval with the required event absent. **UNVERIFIED** applies when capture, IDs or timing cannot establish a required fact. Status is recorded per checkpoint. An explicit failure stays a failure while any other missing checkpoints stay unverified. Missing capture and actual silence receive different verdicts. The short answer has no delegated-task backend or conversation-write requirement.

## Cases and fixed inputs

| Case | Input and intervention | Expected observation and failure conditions |
| --- | --- | --- |
| Short voice turn | Ask “In two Chinese characters, what color do red and blue usually make?” Expect “Purple.” | Correct audible answer on the selected endpoint. A visible answer, incorrect spoken word or wrong endpoint fails when observation is complete. |
| Continue talking while the task runs | Ask “Look up the color code in acceptance sheet A17 in the background and tell me when you are done.” The local fixture returns “Green bamboo-73.” While that task is still pending, ask “What is five plus two?” | Hear “Seven” before backend completion and “Green bamboo-73” afterward. Hold the completion gate until the follow-up has been offered. Log when the voice channel becomes free if a result is queued during playback. Missing or misordered audio, cancellation, or duplicated dispatch fails. |
| Result visible without correct playback | Same delegated input. Test one fault at a time. In one subcase withhold the frontend acknowledgement after the session write. In a second acknowledge the result but suppress its audio. Also remove the capture in a copy of the second case. | A closed observation window without the matching receipt is a frontend failure. Matched receipt plus complete silent capture is a playback failure. Unavailable capture leaves playback unverified. Substituting the previous task's audible “Turquoise-19” fails even when the latest result was acknowledged. |
| Disconnect after completion and before receipt | Same delegated input with a fresh task ID. Allow backend commit while the client is offline. Restore the relay and replay the original request or pending result with a new attempt ID. | Pre/post journal shows exactly one execution and one effect where the fixture has an effect. After reconnect, one acknowledgement for the result and one audible “Green bamboo-73”. A second execution/effect or missing/wrong final result fails. Record receipt retransmissions separately from effect and playback counts. |

Use faked data only for offline replay. For subsequent endpoint tests, use a controlled fixture with a unique token per run and explicit gate release. The synthetic fixtures also include a deliberately duplicated execution and a stale audible result. They contain no real audio.

## Glossary for retained fixture text

The English wording in this protocol explains the fixed test data. The runner uses the exact prompt strings and expected tokens in [the behavior fixtures](../fixtures.py), [the marker digests](../expected_markers.json), and [the Eval fixture events](fixtures.json).

| Fixture key | Prompt in English | Result token in English |
| --- | --- | --- |
| `color` | In two Chinese characters, what color do red and blue usually make? | Purple |
| `followup` | What is five plus two? | Seven |
| `a17` | Look up the color code in acceptance sheet A17 in the background and tell me when you are done. | Green bamboo-73 |
| `previous` | Look up the previous acceptance color code in the background and tell me when you are done. | Turquoise-19 |

In the pinned [Research wire replay](research/charm-audio-replay/README.md), the progress message means “The request was accepted and is still pending.” The native update diagnostic means “Timed out waiting for acknowledgement of the native task update.” The public error starts with “Delivery of the Live task message was not confirmed.” The pinned script, output timelines, and archives retain their original strings and bytes. The behavior-suite missing-receipt case uses a closed observation window, while the fixed wire fixture exercises a timed acknowledgement timeout.

## Comparable measurement

- Start both board and direct-iPhone trials with the phone locked in the same pocket state. Keep model, prompt, speech endpointing, fixture content, scenario, environment and failure window fixed. Randomize or alternate route order in matched pairs. Keep Mac-only measurement as a separate reference.
- Measure short-turn time from the end of the user's final audible word to the first audible word of its matched answer. For async tasks additionally record speech-end to matched audible result, backend completion to frontend receipt, receipt to matched audio, and channel-ready to matched audio. Record reconnect to matched audio in the recovery case. Use one recording clock or calibrated cross-clock anchors and record timing uncertainty.
- Count task-related retrievals of the phone from the pocket during the whole case, including baseline use and recovery. Count cases, observed failures by layer, recordings that are unverified, and successful cases with valid latency. Report raw rows, denominator and paired delta. Include failed and unverified cases in the case totals. Leave nonexistent latency blank. Log planned observation windows and any accepted limits before the device run. The design figures (1–2 s, 100–300 ms and 200 ms additional) remain unvalidated proposals.
- A test operator runs the script and another reviewer classifies the journal, receipt and audible result from the same IDs and timeline before comparing with the operator's verdict. For real routes, corroborate all applicable checkpoints with exported records and an authorized recording or observer. Record build identities, versions, lock state, route and network impairment timing.

## Acceptance layers

| Layer | Required verification |
| --- | --- |
| Offline synthetic | Replay the supplied fixture and compare the expected verdicts, including rejected and unverified rows. Validates the protocol and calculations with deterministic inputs. |
| Board on LAN | Verify physical speaker/microphone on the 1.75C, Mac microphone disabled for the case, an operator in a different room, multiple turns, delegation while conversing and correctly heard final result. Confirm actual board output and record dropouts/echo. Use a matching software build and an approved real capture session. |
| Locked phone away from home | Validate the intended BLE/iPhone/cellular relay with the phone locked and pocketed, outside the home Wi-Fi. Test both voice directions, result delivery, and controlled disconnect/reconnect with exactly one execution. Run matched direct-iPhone cases. Authorization and hardware/relay readiness are prerequisites for this layer. |

## Offline reproduction

In a copy of the attachment directory, run `python3 -I -B check.py fixtures.json > replay.json`. Compare `replay.json` with `results.json`. The checker asserts the expected verdict and metric fields. Inspect `fixtures.json` directly to adjudicate the separate evidence checkpoints and reproduce the first-audio and pickup calculations independently. Keep synthetic and measured traces labeled.
