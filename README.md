# DIY Muse Charm M0 离线候选 0.1.0-rc.1

事项 53 的工程自测候选，留供 Eval 独立复测。事项 49 授权到货前隔离验证。设计和 Intent 按事项 53、51、52 归档的要求实现多轮短问答、委派期间继续对话、结果送到指定端点及断连恢复去重。两篇 Notion 原文沿用归档链接，本次工作取本机附件，无联网读取。 [原设计](https://app.notion.com/p/44899d5c04cc8134b710f61d9a9bc946) · [Intent](https://app.notion.com/p/44899d5c04cc812480b7e4d805353558)

## 复现

在本目录执行。Mac 使用随系统提供的 Python 标准库。输出目录任选候选目录内未使用的名字。

```sh
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py evidence/eval-a --require-network-denial
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py evidence/eval-b --require-network-denial
diff -rq evidence/eval-a evidence/eval-b
```

本次留存的两次隔离命令如下。每次是新 Python 进程，使用独立的内存状态和输出目录，所有参考子进程继承同一网络限制。

```sh
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py evidence/run-a --require-network-denial
/usr/bin/sandbox-exec -f sandbox.sb /usr/bin/python3 -E -s -B run.py evidence/run-b --require-network-denial
diff -rq evidence/run-a evidence/run-b
```

两次退出码为 0。两份目录各 12 个文件，此次比较逐字节相同。事件序号、会话/序列/尝试号、执行和效果 ID、PCM、摘要、判定和夹具虚拟时间均确定。IT 的 unittest 耗时字段可能随复跑变化。Apple Silicon、macOS 27.2、Python 3.9.6 上通过进程沙盒配置 `(deny network*)`。两次 IPv4 回环 UDP connect 探针均返回 EPERM。探针未发送数据或开启监听，文件系统沿用默认允许访问。测试数据路径是进程内回调。运行中使用本地合成样本和默认 OS 工具。

从解压后的 `references/research/charm-audio-replay` 可直接复跑 Research 参考件。以下命令保留文件内的虚拟时间及原始 wire 数据。

```sh
cd references/research/charm-audio-replay
/usr/bin/shasum -a 256 -c SHA256SUMS
/usr/bin/sandbox-exec -f ../../../sandbox.sb /usr/bin/python3 -I -B replay.py
/usr/bin/sandbox-exec -f ../../../sandbox.sb /usr/bin/python3 -I -B replay.py --case normal --emit
/usr/bin/sandbox-exec -f ../../../sandbox.sb /usr/bin/python3 -I -B replay.py --case missing-matching-ack --emit
```

## 两次工程结果

| 用例 | 判定 | 原始轨迹可见的证据 |
| --- | --- | --- |
| short-two-turns | PASS | 同一连接先捕获“紫色”的 PCM 标记，再完成第二轮并捕获“七”的标记。每轮都有唯一任务、结果及端点回执。 |
| pending-followup | PASS | A17 门闩保持 pending，真实走一次同 Relay 的跟进输入与输出。跟进标记“七”完整捕获后才开闩，随后捕获“青竹-73”。 |
| visible-no-receipt | FAIL | 匹配的结果已写本地会话，指定端点 PCM 完整，前端回执一直缺失直到窗口闭合。 |
| receipt-no-audio | FAIL | 匹配的应用层回执已记录，端点捕获完整 96 样本且全为零。 |
| capture-missing | UNVERIFIED | 应用层回执存在。端点记录捕获不可用，没有 PCM 观察。 |
| stale-audio | FAIL | 先形成并过期旧结果“松石-19”。新结果回执匹配，输出缓冲区读回的 PCM 与旧标记一致。原始轨迹保留两个结果 ID。 |
| reconnect-once | PASS | s1 断连后提交效果并完成，离线发送失败。s2 重送原任务及结果，回执前有一次端点去重。计数见下。 |
| reconnect-duplicate | FAIL | 同一意图和任务故意通过假的上游运行第二次，由不同执行 ID 各自完成。效果写入一次，正确端点 PCM 仍捕获一次。 |
| reconnect-duplicate-alias | FAIL | 同一原始意图另用任务及结果 ID 真实进入第二次模拟执行。效果及匹配捕获仍各一次。 |
| truncated-audio | FAIL | 端点读回 64 样本，首段匹配，末段缺失。 |
| wrong-endpoint | FAIL | 读回的样本内容一致，捕获来自 sim-other。指定端点 sim-charm 的应用层回执仍匹配。 |

每次 11 个工程场景、13 个验收轮次、326 条集成原始事件。合计 3 PASS、7 个预期 FAIL、1 UNVERIFIED。轮次含短问答两轮和并行场景的跟进，过期准备步骤只在原始事件中。正常重连的请求发送尝试、结果发送尝试、执行、效果、端点应用回执和匹配捕获计数依次为 2、3、1、1、1、1。两条重复执行反例只将执行计数变为 2，后端判据 FAIL。

IT 事项 51 e646 的原样标准库参考 4 项通过。它在本机验证过 PCM 往返、pending 时可送音频帧、同 ID 重送与模拟状态标记。它的播放标记是状态字段。此候选增加端点输出缓冲区的独立 PCM 读回，分别归档发送、执行、会话、端点应用回执和捕获。Eval 事项 52 e648 的原样判定器复跑 5 PASS、4 FAIL、1 UNVERIFIED，与已验收文件逐字节一致；经同一判定器交叉验证集成证据得到 4 PASS、7 FAIL、1 UNVERIFIED，共 12 行。交叉验证把两轮短问答投影为两行，按原始意图归并跨任务 ID 的执行，使用观察到的非零 PCM 派生兼容字段 `audible`。

`tick` 是用例内日志顺序号。兼容投影把它填进 Eval 旧格式的 `ms` 字段，派生差值同样只有顺序单位。IT 的 unittest 耗时是执行参考脚本的时间。Research 的 `at_ms` 是夹具时钟。端点标记的样本数和采样率是生成配置。以上均不能宣传为真机首音延迟、回传速度、失败率、手机取机次数或真实可闻结果。

## 固定版协议对照

事项 50 e661 的归档 SHA-256 为 `50e4148cfb9ae079cd38bc9f79991d570137d7937608062cfcf3c7df5a40af28`。对应 Qwen Audio Agent 2.3.0 源码 `399fda964338fa8fa3a683a3330bda230a79efca` 和 GCP 7.0.0。Research 自带脚本的正常/缺确认轨迹分别为 59/60 条，两次沙盒复跑均与原附件逐字节一致。候选的 `FixedWireUpstream` 读取 JSONL 内层 payload，实现同一个 `Upstream` 适配端口，复用 `MacRelay`、`Device` 与端点缓冲捕获。适配器从 Gateway 侧原始音频消息重新切片，逐条对比固定的设备侧消息，再把重组样本送入模拟输出。它保存自己的新轨迹和 Research 原始轨迹。

| 检查 | normal | missing-matching-ack |
| --- | --- | --- |
| 后台记录、会话 | 从公开 `task.completed` 读到夹具终态，Relay 本地会话独立写入 | 相同；线上持久会话需另查 |
| Gateway 到语音前端 | `session.commentary.append` 在夹具 800 ms 发出，810 ms 错 ID 被忽略，950 ms 的 `appended.client_event_id` 匹配 | 同一个错误 ID 被忽略，直到 5800 ms 窗口闭合未收到匹配 ID，FAIL |
| 设备端点应用层回执 | 此候选模拟端点已确认缓冲的结果 | 相同；此回执与 Gateway 到前端的确认分别记录 |
| 独立 PCM | 4800 B、首末段匹配，SHA-256 `7e0993caefaf0715c69c3b7c8832d88b061c4c7599f41c1df522f2d972f066e5` | 相同；真实声学输出均未观察 |

- 握手夹具验证 `session.hello`、`session.ready.request_event_id`、7.0.0、能力交集和 `voice.ready` 的 24 kHz。实际接入还需验证 owner、voice ownership、`openai-live` 的选择、会话和 lease generation。测试范围是一个夹具连接。
- 固定版 GCP 外侧为 24 kHz 单声道 PCM16LE。此用例上行 3×960 B。下行 `audio.delta.audio` 在 Gateway 侧为 3840+960 B，按 4096 个 base64 字符切片后为 3072+768+960 B。分片保留 `responseId`、`turnId`、`sampleRate`，超限事件的 `event_id` 加序号后缀。`audio.done` 定义生成边界。两轮与重连的行为夹具为 16 kHz、3×32 样本的非音乐标记，使用进程内请求和结果封包。它与固定版 wire 夹具各自用对应的 PCM 长度和证据通道。
- 公开 `task.completed` 是任务投影，模拟会话写入有单独日志。Gateway 到语音前端的确认依据是同一 provider 连接的出站 `event_id` 和入站 `client_event_id`，及对齐的 Gateway 诊断。适配器不会从 Relay 通用 `error`、设备 `playback.*` 或 `audio.done` 推断独立回执或播放。真实设备协议尚无本候选的结果缓冲回执。实际音频缺 commentary 请求 ID，夹具在已知单任务场景用任务、共同 turn 和 response ID 做工程关联。重叠语音需通过唯一内容和独立听证验证。
- 进程内行为模型采用稳定任务 ID、同一 Relay 实例、内存会话、任务表与端点去重。短问答可在门闩等待期间运行。执行副作用账本按原始意图存储，重连结果缓存保留到一次匹配的应用层 ACK。重启、跨进程持久去重、时钟、重排、积压和硬件半双工还未验证。两轮复用会话和语音路径，回复由固定输入决定。真实 GCP transient reconnect 需要稳定设备身份、清理旧 PCM 队列、新 hello/ready、重新确认 voice readiness 和所有权；经过协商的 owner/session 有界 replay 恢复任务状态。样例 Relay 本身不自动重连，task replay 不保证重放语音。真实结果恢复仍需将同任务的终态、可重送结果及前端确认连通，在现有记录上补送，避免再次委派。
- Research 的 ESP32-C3 AI Passport 参考为半双工，驱动、时钟与 Waveshare ESP32-S3-Touch-AMOLED-1.75C 的兼容性待证。样例是独立入口，已装 Desktop 二进制未比对固定提交，随包 Relay 未确认。IT 记录已有 Gateway 回环 3101。若 Relay 也使用样例通配 3101 会冲突，正式联调前需确认两个入口及所有权。当前无真实地址、令牌或服务操作。

## 复核材料及开放事项

- `model.py`、`fixed_wire.py` 是可替换实现。`cases.py`、`fixtures.py` 固定输入和故障注入。`assess.py` 从保留的 JSONL 和独立标记 SHA 重新判定。`eval_projection.py` 负责兼容映射。
- `evidence/run-a/events.jsonl` 的 `source` 字段区分独立观察来源。按用例和 `task_id/result_id/endpoint_id/intent_id` 查找会话写入、端点确认与捕获。捕获按 `intended_result_id` 选择观察窗口，再检查实际 task/result、`observed_endpoint`、执行 ID、sample offsets 和每帧字节。将解码样本按帧与 `expected_markers.json` 对照，保留缺失观察。重连按 `intent_id` 统计不同 execution ID，再对照 effect ID、s1/s2、seq、attempt、原句及最终捕获。
- `wire-*.jsonl` 是固定版适配的原始送达和输出缓冲证据。`research-*.jsonl` 是未经修改的参考重放。`verdicts.json`、`wire-verdicts.json` 和 `summary.json` 可在独立判定之后对照。 `MANIFEST.json` 记录候选文件及双跑验证范围。
- 真 Mac Qwen 基线仍缺已装版本/实际 Relay 入口、活跃 provider、owner、真实前端回执、会话导出和声音基线。该阶段需单独授权的实际服务与音频观测。
- LAN 真板待取得 1.75C，验证 codec/I²S/DMA、板端收放音、板载时钟、缓冲、网络和声学数据。当前只有内存读回。
- 远程 iPhone 锁屏与手机基线待授权的实机、手机 BLE/蜂窝/Tailscale、前后台过渡及匹配路由。IT 仅观察到现有 Tailscale 状态与蓝牙开启，iPhoneOS SDK 与 simctl 在所选工具链不可用，手机外部音频桥及真实直用手机的取机/首音测量仍缺证据。
- 产物留在本机临时目录和内部归档。需由 Engineering Lead 安排 Eval 对冻结候选独立复测并随项目保全。实机范围另行验收。
