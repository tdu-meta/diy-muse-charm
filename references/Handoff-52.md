# DIY Muse Charm — Independent end-to-end acceptance

**Intent.** Verify that a user can converse, delegate a task, hear the correct result and recover from a disconnect without repeating execution, while the iPhone remains locked in a pocket.

**Source.** Orca item 52 · [DIY Muse Charm project design](https://app.notion.com/p/44899d5c04cc8134b710f61d9a9bc946)

**Delivered.** Acceptance protocol v1 covers short voice turns, continuing to converse while a task is pending, results present in the conversation without playback, and reconnecting after commit but before receipt. The protocol defines how an independent reviewer correlates task, result and endpoint across backend completion, conversation write, frontend receipt and audible playback. It distinguishes observed failure from missing or uncorrelatable evidence.

**Acceptance evidence.** The offline checker classified ten synthetic traces as five passes, four failures and one unverified. It was run twice in a network-denied local sandbox with identical JSON output. The valid reconnect had one execution and one effect and delivered the correct result. The negative reconnect had two execution starts despite correct audio. An acknowledged, silent result failed under complete observation. Removing the audio observation made playback unverified. An audible stale result failed even with a valid receipt for the new task.

The matched example inputs produced board/phone first-audio times of 800/650 ms for the short turn and 1,800/1,700 ms for the delegated result, with 0/1 phone pickups in each pair. These are calculations from synthetic timestamps and actions. Board-on-LAN performance, actual transport, acoustic correctness, locked-pocket operation away from home and a real direct-iPhone baseline remain unverified. The project’s candidate latency figures were kept outside the verdict.

**Evidence and reproduction.** Orca item 52 carries the [protocol](protocol.md), [fixtures](fixtures.json), [checker](check.py), and [results](results.json). From a directory containing copies, run `python3 -I -B check.py fixtures.json > replay.json`, then `cmp results.json replay.json`. The protocol provides a separate manual adjudication procedure using the fixture rows and agreed inputs.
