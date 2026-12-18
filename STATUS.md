# RouteReplay 1.0.2 状态卡

- **版本**：1.0.2（完整公开版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，公开）。
- **安装包**：`dist/RouteReplay-1.0.2-Setup.exe`（单文件安装器，内嵌完整运行时、APK、便携 Python、Frida 16/17 与教程）。
- **1.0.2 修复**：relay 定位更新改为后台合并线程（不再阻塞路线 ACK；连续 8 帧无 GNSS 才中止）；自动开始/结束阶段增加 WAIT 保活（每 3 秒）防止路线 APK 20 秒读取超时；快速 UI 桥接超时放宽；结束前最后一次定位未确认时继续结束确认。
- **验证**：Python 162 项通过（1 skip）；面板回归通过；1.0.2 relay 在 MuMu 6.8.23 实例 15 上手动路线烟测 4/4 帧 GNSS 成功；未重新起跑正式运动。
- **核心边界**：不自动登录/同意协议/提交；起跑命令可能已发送或状态未知时保留实例；helper 注入失败有限重试，连续 attach 杀目标时仅在未起跑且流程自有实例下自动冷重启一次。
- **构建**：`python installer/build-installer.py --runtime <完整版本目录> --version 1.0.2`；详见 `installer/README.md`。
- **文档**：`使用教程.md`、`README.md`、`Release-1.0.2.md`。
- **公开仓库注意**：不得提交 `data/`、账号凭据、host token、模拟器镜像或 >45MB 安装产物；安装器仅作为 GitHub Release 资产发布。
