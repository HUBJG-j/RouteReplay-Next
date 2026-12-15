# 0.9.0 界面与模式改动

- 新增进入模式门：启动模拟模式 / 调试配置模式。
- 启动模拟模式参数只读；调试配置模式仅编辑参数；右下角切换。
- 模拟运行中禁止切换到调试配置（按钮禁用 + 调试编辑锁定）。
- 配置下拉选择即打开，无需再点按钮。
- 删除旧 Android 15 诊断按钮及说明。
- 实例显示统一为「Android实例」，选择框直接回显上次使用的实例。
- 默认值：体育应用 1.2.1、目标公里数 2.1、配速 4:10。
- 实时监视 UI 优化（状态色卡片/摘要/展开保持）。
- 后端版本号 0.9.0；新增运行时位于 `..\RouteReplay-Next-Runtime`。
- 启动方式改为独立应用窗口（Chrome/Edge `--app` + 独立 user-data-dir，窗口尺寸 1440×1040），无浏览器标签栏/地址栏；`.\Start.cmd` 可直接启动该窗口。
- 新增应用图标 `assets/route-replay.ico`，桌面快捷方式 `路线回放.lnk` 使用该图标并通过 `pythonw.exe` 静默拉起控制台。
- 修复 pythonw 启动导致 PowerShell 不等 relay/helper 结束而误报 `MuMu relay stopped with an error.`：服务与 `ROUTE_PYTHON` 一律使用同目录 `python.exe`。
- 新建 MuMu 实例自动以当前 RouteReplay 配置名命名（如 profile_a、profile_b）；现有 MuMu 实例 15→profile_a、16→profile_b。
