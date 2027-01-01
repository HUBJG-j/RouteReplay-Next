# RouteReplay 1.3.2 状态卡

- **版本**：1.3.2（完整安装版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，当前公开）。
- **安装包**：`dist/RouteReplay-1.3.2-Setup.exe`（SHA-256 `325b4d64c5feb6fc88c6e768a30f4c1a35e0cdbfb026dd688e70ab724e935439`，约 311.9 MB；内嵌运行时、APK、便携 Python、协议依赖与教程）。
- **1.3.2 适配**：MuMu 官方升级至 6.8.25.0（main 1.8.25.6375、Android 15 引擎 15.8.25.6376、Android 12 引擎 12.8.23.6318）；Android 12 `libRenderer.dll` 大小 13,903,864 字节、SHA-256 与 6.8.23.0 相同，沿用已校验 ABI，不假设新偏移。
- **适配实测**：实例 15（Android 12）完成启动适配，保留的 1.2.1 arm64 应用与登录态进入开始页；relay Ready 并注入 2 个 GNSS 定位点后恢复原位置，helper attach 并 Ready；未发送起跑命令、未开始运动、未上传记录。
- **1.3.1 修复（沿用）**：协议提交前 WGS-84→GCJ-02；版本切换取消不切换；完成日历移至入口主界面。
- **1.3.0 功能**：协议模式顶部切换体育应用 1.1.0 / 1.2.1；企业微信扫码登录；批量协议提交校验登录态与参数；移除 `default`；看成绩模式。
- **协议安全**：TOKEN/SECRET 仅用 Windows DPAPI 加密保存，不存密码；提交类请求不自动重试，结果未知要求人工核对；传感器失败可单独补传。
- **日历**：直接显示在入口主界面，各模式共用；协议服务端接受并返回 sportId 计 1 次，标记“协议 · 待审”；模拟器结束确认标记“模拟器 · 已确认结束”。
- **验证**：Python 217 项通过（1 skip）；面板回归通过；升级安装保留 data 目录（安装前后文件数一致），`/api/ping` 与 `/api/gate` 返回 1.3.2 及 2 个配置；桌面、开始菜单与 DeskBox 快捷方式均指向 1.3.2。真实账号登录、扫码确认和真实上传仍由用户最终测试。
- **构建**：`python installer/build-installer.py --runtime <RouteReplay-Next-Runtime>\versions\0.9.0 --version 1.3.2`；协议依赖 vendor 在 `desktop/protocol_engine/vendor/`；二维码库 vendor 在 `desktop/qrcode.js`。
- **文档**：`使用教程.md`、`README.md`、`Release-1.3.2.md`、`Release-1.3.1.md`、`Release-1.3.0.md`。
- **公开仓库注意**：不得提交 `data/`、账号会话、host token、安装产物 >45MB；安装器仅作为 GitHub Release 资产发布。
