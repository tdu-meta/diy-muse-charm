# DIY Muse Charm · Mac 与 iPhone 测试环境检查表

来源 [Orca 事项 51](item:51) 和 [项目启动](item:49)。Mac 样本采于 2026-12-31 19:50（太平洋时间）。项目目标是让随身设备在手机锁屏时收音、委派并播出正确结果，断网恢复后任务不重复执行。此次检查的范围是环境和离线参考用例。

## 本机已核实

- Apple Silicon、macOS 27.2。Python 3.9.6 可直接运行标准库测试。已选的 Apple 工具链是 Command Line Tools。未发现常规安装目录中的 Xcode，当前工具链找不到 iPhoneOS SDK 或 `simctl`。无法用这套工具链构建 iPhone 应用或运行 iOS 模拟器。
- Qwen Audio Agent Desktop 2.3.0 正在运行。已核对到的本地 Gateway 监听仅限回环接口。本机 PATH 未找到独立 `qwenaudio` 命令。没有走业务接口或尝试连接 Gateway。
- Mac 的 Tailscale 正在运行。状态清单里有一台标记为 iOS/iPadOS 且显示在线的对端。未确认设备归属、它是否在用蜂窝网络或实际端到端可达性。Mac 蓝牙控制器开启，未扫描或配对。

## 四段实机检查

| 段 | 当前证据与缺口 | 最小联调步骤 | 所需权限 |
|---|---|---|---|
| 同一局域网 | 本机 Gateway 已知监听只接受本机连接。板端 Device Relay 协议与双向音频未验证。 | 在可信局域网用匹配版本客户端和隔离测试 Relay，先往返合成帧并核对顺序、长度与回复。板子到货后用板载麦克风和扬声器完成多轮，并记录实际播出。 | 授权运行隔离 Relay/Gateway 和有限局域网访问。若用 iPhone，按系统提示批准本地网络权限。实录阶段另获麦克风与播放授权。 |
| iPhone 蜂窝经 Tailscale 到 Mac | Mac 侧 Tailscale 运行正常，只见在线标记。当前已知 Qwen 监听无法从远端直接连接。iPhone 包与版本未核实。 | 先确认目标 iPhone 和受支持的测试客户端。关 Wi-Fi 从蜂窝侧只验证测试 Gateway 连接，再用合成帧测双向传输。分别记录已联网、Gateway 认证及收到回复。 | 机主操作手机及蜂窝切换。若需要，授权配对、Tailscale 接入与隔离测试监听。无可用 iPhone 构建时，先授权 Xcode、签名和测试安装。 |
| 手机锁屏 | 尚无实机证据。前台连通不能证明锁屏可收发。iOS 后台模式也不能保证应用持续活跃。 | 先前台建立基线。锁屏后测试发起、收到正确回复与实际播出。短暂断网后以同一任务 ID 重连，分别记录后台完成、前台收到、设备实际播出和执行次数。 | 机主明确授权锁屏、断网恢复和实机时段。若涉及真实音频、后台音频配置或测试安装，分别批准。 |
| BLE | 仅核实 Mac 蓝牙控制器开启。没有板端、iPhone GATT、分帧或后台重连证据。 | 板子到货后，在 iPhone 前台完成发现、连接、订阅通知与回写，记录分帧、丢失与解析结果。再用同样的合成样本验证锁屏重连，最后测实际板载录音与扬声器输出。 | 授权实机 Bluetooth 权限、扫描及配对。有固件或连接设置变更时另按工程授权处理。 |

公开文档列出的 LAN、Tailscale Gateway 和配对流程面向开发版本。需核对客户端和 Gateway 版本。当前 Desktop 安装和已知监听只支持本次环境核验，未验证外部 PCM 输入、Device Relay 或 iPhone 转发能力。相关入口本次未运行。 [Qwen Mobile](https://qwenaudio.github.io/qwen-audio-agent/getting-started/mobile) · [Qwen 远程连接](https://qwenaudio.github.io/qwen-audio-agent/operations/remote-access) · [Tailscale iOS](https://tailscale.com/docs/install/ios) · [Apple 本地网络隐私](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy) · [Apple Core Bluetooth 后台行为](https://developer.apple.com/library/archive/documentation/NetworkingInternetWeb/Conceptual/CoreBluetooth_concepts/CoreBluetoothBackgroundProcessingForIOSApps/PerformingTasksWhileYourAppIsInTheBackground.html)

## 可立即运行的离线路径

将事项附件 `diy-muse-charm-offline-m0.py` 下载到任意本地目录，在该目录运行：

```sh
/usr/bin/python3 -I -B diy-muse-charm-offline-m0.py
```

本机实测 `Ran 4 tests`、`OK`。脚本用内存中的合成 PCM、模拟任务和状态记录，覆盖音频字节往返、后台待处理时继续传帧、丢失接收确认后同一 ID 只执行一次，以及区分后台完成、转发收到和模拟播放。只依赖 Python 标准库。没有打开端口、调用外部 API、启用麦克风或输出音频。重连仅模拟同一进程内的传输中断。这是接口行为参考用例，未连接 Qwen 或板端协议，也未验证持久去重、锁屏、BLE 或真实播报。
