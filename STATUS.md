# RouteReplay 1.3.1 状态卡

- **版本**：1.3.1（完整安装版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，当前公开）。
- **安装包**：`dist/RouteReplay-1.3.1-Setup.exe`（SHA-256 `48dc98f8d43ffc34e801e8b96ff3c81a45a486777dd4e6ff73fc748f4a8e5780`，约 311.9 MB；内嵌运行时、APK、便携 Python、协议依赖与教程）。
- **1.3.1 修复**：协议提交前将软件路线（WGS-84）转换为学校 App/高德 GCJ-02，修正提交记录地图位置向西北偏移约 500 米；版本切换确认框点“取消”恢复原版本且不发送切换请求；完成日历移到入口主界面（宽屏与模式选择并排，窄屏上下排列）。
- **1.3.0 功能**：协议模式顶部可切换体育应用 1.1.0 / 1.2.1；企业微信扫码登录（同时保留账号密码/图形码/动态码）；批量协议提交只允许登录且登录态有效、参数完整的配置；移除 `default` 实例；主页“看成绩模式”（只加载 Android 12 兼容补丁并进入“锻炼记录”）。
- **协议安全**：TOKEN/SECRET 仅用 Windows DPAPI 加密保存，不存密码；只做当前结束时间提交；提交类请求不自动重试，结果未知要求人工核对；传感器失败可单独补传不重复计数。
- **日历**：直接显示在入口主界面，各模式共用；协议服务端接受并返回 sportId 计 1 次，标记“协议 · 待审”；模拟器结束确认标记“模拟器 · 已确认结束”；`default` 旧数据不再计入或显示。
- **验证**：Python 217 项通过（1 skip，含 GCJ-02 转换与协议测试）；面板回归通过；无头 Chrome 验证主界面并排日历、版本取消不切换、日历不在模式页显示；安装 1.3.1 后再次验证以上界面；安装版的协议路线代码验证 WGS-84→GCJ-02 转换正确。真实账号登录、扫码确认和真实上传仍由用户最终测试。
- **构建**：`python installer/build-installer.py --runtime <RouteReplay-Next-Runtime>\versions\0.9.0 --version 1.3.1`；协议依赖已 vendor 在 `desktop/protocol_engine/vendor/`；二维码库 vendor 在 `desktop/qrcode.js`（qrcodejs / Kazuhiko Arase，MIT）。
- **文档**：`使用教程.md`、`README.md`、`Release-1.3.1.md`、`Release-1.3.0.md`、`Release-1.2.1.md`、`Release-1.2.0.md`。
- **公开仓库注意**：不得提交 `data/`、账号会话、host token、安装产物 >45MB；安装器仅作为 GitHub Release 资产发布。
