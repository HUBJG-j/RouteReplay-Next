# RouteReplay 1.3.0 状态卡

- **版本**：1.3.0（完整安装版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，当前公开）。
- **安装包**：`dist/RouteReplay-1.3.0-Setup.exe`（SHA-256 `bb21e279dd82c5a9736b0b5bed7661bbede41265c15d64ddd669d068e4800190`，约 311.9 MB；内嵌运行时、APK、便携 Python、协议依赖与教程）。
- **1.3.0 新增**：协议面板顶部可切换并保存体育应用 1.1.0 / 1.2.1；企业微信扫码登录（同时保留账号密码/图形码/动态码）；批量协议提交只允许登录且登录态有效、参数完整的配置，后端派发前再全量校验；移除 `default` 实例；主页新增“看成绩模式”（只加载 Android 12 兼容补丁并进入“锻炼记录”，不开始运动、不加载桥接/路线、不写日历）。
- **1.3.0 附带**：入口页选择已有实例或新建实例；看成绩流程在应用有进行中运动时安全停止；协议版本切换在任务/登录/回放中禁用；批量资格在界面实时标记。
- **协议安全**：TOKEN/SECRET 仅用 Windows DPAPI 加密保存，不存密码；只做当前结束时间提交；提交类请求不自动重试，结果未知要求人工核对；传感器失败可单独补传不重复计数。
- **日历**：协议服务端接受并返回 sportId 计 1 次，标记“协议 · 待审”；模拟器结束确认标记“模拟器 · 已确认结束”；`default` 旧数据不再计入或显示。
- **验证**：Python 216 项通过（1 skip，含新增 QR、批量登录态、版本切换、看成绩流程与路由测试）；面板回归通过；无头 Chrome 验证入口页、协议二维码、看成绩页面；测试用 MuMu Android 12 实例实际跑通看成绩流程并进入“锻炼记录”，未开始运动；本机安装 1.3.0 后再次验证登录态保持、二维码显示和看成绩页面。真实账号登录提交/扫码确认由用户最终测试。
- **保留修复**：1.2.1 修复日历/协议样式截断（登录弹窗居中）和“回到主界面”按钮；1.0.2 relay 保活；1.0.3 启动适配就绪等待。
- **构建**：`python installer/build-installer.py --runtime <RouteReplay-Next-Runtime>\versions\0.9.0 --version 1.3.0`；协议依赖已 vendor 在 `desktop/protocol_engine/vendor/`；二维码库 vendor 在 `desktop/qrcode.js`（qrcodejs / Kazuhiko Arase，MIT）。
- **文档**：`使用教程.md`、`README.md`、`Release-1.3.0.md`、`Release-1.2.1.md`、`Release-1.2.0.md`。
- **公开仓库注意**：不得提交 `data/`、账号会话、host token、安装产物 >45MB；安装器仅作为 GitHub Release 资产发布。
