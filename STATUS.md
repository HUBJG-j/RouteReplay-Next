# RouteReplay 1.2.1 状态卡

- **版本**：1.2.1（完整安装版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，当前公开）。
- **安装包**：`dist/RouteReplay-1.2.1-Setup.exe`（单文件安装器，内嵌运行时、APK、便携 Python、协议依赖与教程）。
- **1.2.1 修复**：恢复完整日历/协议/弹窗样式（修复协议登录弹窗落在视口外、点击按钮看似无反应）；右下角按钮改为“回到主界面”，模拟器回放、协议任务和协议登录进行中禁用。
- **1.2.0 新增**：三模式并列（协议模式 / 模拟器回放 / 配置模式）；协议模式整合 MIT `hust-nailong-sports` 快照（分支 `feat/v61-backdated-upload`，commit `8f842b0`），CAS 登录 + `v6.1/savesports` + 20 Hz 传感器；支持体育应用 1.1.0 / 1.2.1。
- **协议安全**：TOKEN/SECRET 仅用 Windows DPAPI 加密保存，不存密码；只做当前结束时间提交；提交类请求不自动重试，结果未知要求人工核对；传感器失败可单独补传不重复计数。
- **日历**：协议服务端接受并返回 sportId 计 1 次，标记“协议 · 待审”；模拟器结束确认标记“模拟器 · 已确认结束”；历史记录自动回填。
- **验证**：Python 206 项通过（1 skip，含上游协议测试与新增协议测试）；面板回归通过；无头 Chrome 页面加载验证通过；真实账号登录/提交由用户最终测试。
- **保留修复**：1.0.2 relay 后台定位/Wait 保活；1.0.3 启动适配 zygote64/AMS/网络就绪等待。
- **构建**：`python installer/build-installer.py --runtime E:\work\RouteReplay-Next-Runtime\versions\0.9.0 --version 1.2.1`；协议依赖已 vendor 在 `desktop/protocol_engine/vendor/`。
- **文档**：`使用教程.md`、`README.md`、`Release-1.2.1.md`、`Release-1.2.0.md`、`desktop/protocol_engine/README.md`。
- **公开仓库注意**：不得提交 `data/`、账号会话、host token、安装产物 >45MB；安装器仅作为 GitHub Release 资产发布。
