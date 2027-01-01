# DIY Muse Charm

当前版本为已验收的 M0 离线集成 `0.1.0-rc.1`。设备模拟和 Mac Relay 以进程内传输复现多轮对话、并行委派、端点回执和重连去重。固定版夹具另外复现 Qwen Audio Agent 2.3.0 / GCP 7.0.0 的帧传输和前端确认。

- [技术架构、待定取舍与 M0–M2 里程碑](docs/ARCHITECTURE.md)是事项 55 的原样评审稿，待主人确认。
- [运行入口](run.py) · [断网沙盒](sandbox.sb) · [独立判据](references/protocol.md) · [冻结的工程回放摘要](evidence/run-a/summary.json)

## 离线复现

从仓库根目录执行。使用 macOS 自带 Python 3.9 和标准库，需要可用的 `sandbox-exec`。复跑输出保存在仓库外的临时目录。

```sh
replay_root="$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/diy-muse-charm-replay.XXXXXXXX")"
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py "$replay_root/run-a" --require-network-denial
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py "$replay_root/run-b" --require-network-denial
/usr/bin/cmp "$replay_root/run-a/events.jsonl" "$replay_root/run-b/events.jsonl"
/usr/bin/cmp "$replay_root/run-a/verdicts.json" "$replay_root/run-b/verdicts.json"
/usr/bin/cmp "$replay_root/run-a/wire-verdicts.json" "$replay_root/run-b/wire-verdicts.json"
```

预期每轮 11 个集成场景、13 个验收轮次、326 条事件，判定为 3 PASS、7 个预期 FAIL 和 1 UNVERIFIED。固定协议正常案确认成功，缺匹配确认案达到夹具超时，两案均捕获 4,800 字节合成 PCM。

## 版本与勘误

标签 `offline-v0.1.0-rc.1` 对应 `faba8177594224910b3c4a38a755228bbb952a15`。这是从事项 53 e664 的验收 ZIP 当下导入的历史快照。快照的清单只适用于标签下的文件。当前 `main` 另有一次文档提交。

```sh
git show offline-v0.1.0-rc.1:MANIFEST.json
git show offline-v0.1.0-rc.1:README.md
```

原 README 的文件数以 e670 勘误为准。每轮输出 13 个文件，Eval 独立双跑中 12 个逐字节一致，唯一差异是 `it.txt` 的 xcrun 沙盒拒写警告里的随机缓存文件名。投影时间差以事件序号计，取机次数未观测，零值是占位。行为用例的缺回执依据观测窗闭合，固定协议用例另有夹具计时超时。 [事项 53 验收与勘误](item:53)

## 实测范围

真实 Mac 上的 Gateway、Relay、前端确认和时延基线，ESP32-S3-Touch-AMOLED-1.75C 居家链路、BLE/手机中继、锁屏外出和直用手机基线均待实测。实际首音、取机数、真实播放与持久恢复留待这些阶段核验。 [事项 55 架构评审](item:55)
