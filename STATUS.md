# RouteReplay 1.0.1 状态卡

- **版本**：1.0.1（完整公开版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，公开）。
- **安装包**：`dist/RouteReplay-1.0.1-Setup.exe`（单文件安装器，内嵌完整运行时、APK、便携 Python、Frida 16/17 与教程）。
- **1.0.1 变更**：支持 MuMu 6.8.23.0 Android 12 renderer 指纹 `d472cd6b...4946`；GNSS/传感器偏移未改；guest libnb/libhoudini 哈希未变；MuMu 更新后体育应用 ABI 被重置时由既有 APK 检查自动 arm64 覆盖安装。
- **验证**：Python 159 项通过（1 skip）；面板回归通过；MuMu 6.8.23 上启动适配成功、relay 实测输出 4 帧 GNSS、helper attach 到 Ready、体育应用首页正常；未起跑/提交。
- **核心边界**：不自动登录/同意协议/提交；起跑命令可能已发送或状态未知时保留实例；helper 注入失败有限重试，连续 attach 杀目标时仅在未起跑且流程自有实例下自动冷重启一次。
- **构建**：`python installer/build-installer.py --runtime <完整版本目录> --version 1.0.1`；详见 `installer/README.md`。
- **文档**：`使用教程.md`、`README.md`、`Release-1.0.1.md`。
- **公开仓库注意**：不得提交 `data/`、账号凭据、host token、模拟器镜像或 >45MB 安装产物；安装器仅作为 GitHub Release 资产发布。
