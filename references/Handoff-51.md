# DIY Muse Charm Mac and iPhone Environment Check

**Intent.** Establish the pre-hardware environment and an offline starting point for the voice relay. Source [Orca item 51](item:51), under [project kickoff](item:49).

**Verified on the Mac.** Apple Silicon, macOS 27.2 and Python 3.9.6. Qwen Audio Agent Desktop 2.3.0 was running with the observed Gateway listener bound to loopback. The existing Tailscale runtime was running and listed an online iOS/iPadOS peer. The Mac Bluetooth controller was on. The selected Command Line Tools did not provide an iPhoneOS SDK or `simctl`.

**Evidence.** The attached environment checklist records the four test segments and the scope of each observation. The attached `diy-muse-charm-offline-m0.py` ran four tests successfully on the Mac with `/usr/bin/python3 -I -B`. It uses generated PCM and an in-memory fake relay to check frame transfer, voice while a job is pending, duplicate submission with one task ID, and separate backend completion, receipt and mock playback.

**Applicability.** The environment inventory and reference fixture satisfy the pre-hardware check. The fixture models reconnect within one running process. LAN and cellular reachability, physical iPhone lock-screen behavior, BLE transfer, persistent deduplication and actual playback are outside the verified scope.
