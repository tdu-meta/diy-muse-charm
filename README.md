# DIY Muse Charm

当前版本为已验收的 M0 离线集成 `0.1.0-rc.1`。设备模拟和 Mac Relay 以进程内传输复现多轮对话、并行委派、端点回执和重连去重。固定版夹具另外复现 Qwen Audio Agent 2.3.0 / GCP 7.0.0 的帧传输和前端确认。

- [架构 v0.2、已确认取舍与 M0–M2 验收](docs/ARCHITECTURE.md)记录事项 55 e684 的产品决定及 e686 的架构和测试要求。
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

标签 `offline-v0.1.0-rc.1` 对应 `faba8177594224910b3c4a38a755228bbb952a15`。这是从事项 53 e664 的验收 ZIP 当下导入的历史快照。快照的清单只适用于标签下的文件。`main` 的后续提交记录评审稿和已确认架构 v0.2，适用的实现与离线证据仍由标签追溯。

```sh
git show offline-v0.1.0-rc.1:MANIFEST.json
git show offline-v0.1.0-rc.1:README.md
```

原 README 的文件数以 e670 勘误为准。每轮输出 13 个文件，Eval 独立双跑中 12 个逐字节一致，唯一差异是 `it.txt` 的 xcrun 沙盒拒写警告里的随机缓存文件名。投影时间差以事件序号计，取机次数未观测，零值是占位。行为用例的缺回执依据观测窗闭合，固定协议用例另有夹具计时超时。 [事项 53 验收与勘误](item:53)

## 里程碑与验收范围

- **M0** 离线集成已验收。真实 Mac 上的 Gateway、Relay、前端确认与时延基线仍待实测。
- **M1** 居家真板首版要支持在播报过程中随时用语音打断，并在对话空档自动简短播出后台结果。1.75C 上的播放中插话、首字保留、回声控制和播报仲裁均待真板验收。
- **M2** 优先验证挂件经 BLE 连接锁屏 iPhone，由手机中继到 Mac。待复验语音打断、自动播报、断网恢复，并与直用手机比较真实首音和取机次数。

三项产品决定的实测证据留待相应阶段补齐。 [事项 55 架构与决策记录](item:55)
