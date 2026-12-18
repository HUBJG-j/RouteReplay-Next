# RouteReplay 1.0.3 状态卡

- **版本**：1.0.3（完整公开版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，公开）。
- **安装包**：`dist/RouteReplay-1.0.3-Setup.exe`（单文件安装器，内嵌完整运行时、APK、便携 Python、Frida 16/17 与教程）。
- **1.0.3 修复**：Android 12 启动适配重启框架后，同时等待包管理服务、Activity 服务、zygote64 与默认网络连续两次稳定（最长 90 秒）；maps/zygote64 短暂缺失重试；避免“Android 12 Zygote 尚未就绪”和清理时 ADB 状态查询失败。保留 1.0.2 的 relay 后台定位与 WAIT 保活修复。
- **验证**：Python 163 项通过（1 skip）；面板回归通过；1.0.3 安装启动通过；实例 15 实机启动适配 10 秒成功（zygote64/system_server/package/activity/network 全部就绪）。
- **核心边界**：不自动登录/同意协议/提交；起跑命令可能已发送或状态未知时保留实例；helper 注入失败有限重试，连续 attach 杀目标时仅在未起跑且流程自有实例下自动冷重启一次。
- **构建**：`python installer/build-installer.py --runtime <完整版本目录> --version 1.0.3`；详见 `installer/README.md`。
- **文档**：`使用教程.md`、`README.md`、`Release-1.0.3.md`。
- **公开仓库注意**：不得提交 `data/`、账号凭据、host token、模拟器镜像或 >45MB 安装产物；安装器仅作为 GitHub Release 资产发布。
