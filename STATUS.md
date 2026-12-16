# RouteReplay 1.0.0 状态卡

- **版本**：1.0.0（完整安装版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支）。
- **安装包**：`dist/RouteReplay-1.0.0-Setup.exe`（单文件安装器，内嵌完整运行时、APK、便携 Python、Frida 16/17 与教程）。
- **安装布局**：默认 `%LOCALAPPDATA%\Programs\RouteReplay`；数据在安装目录 `data\`；创建桌面/开始菜单快捷方式与卸载项。
- **验证**：Python 158 项通过（1 skip）；面板回归通过；两个配置完整自动回放并确认结束；安装器静默安装与安装后启动已实测。
- **核心边界**：不自动登录/同意协议/提交；起跑命令可能已发送或状态未知时保留实例；helper 注入失败有限重试，连续 attach 杀目标时仅在未起跑且流程自有实例下自动冷重启一次。
- **构建**：`python installer/build-installer.py --runtime <完整版本目录> --version 1.0.0`；详见 `installer/README.md`。
- **文档**：`使用教程.md`（完整教程）、`README.md`、`Release-1.0.0.md`。
- **发布注意**：不得提交 `data/`、账号凭据、host token、模拟器镜像或 >45MB 安装产物；安装器仅作为 GitHub Release 资产发布。

- **使用边界**：仅限学习和授权隔离测试，禁止违规使用、改造或传播，详见 [免责声明](DISCLAIMER.md)。
