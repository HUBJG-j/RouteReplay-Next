# RouteReplay 0.9.0 状态卡（新界面版，独立代码库）

- **新源码库**：`.`（独立 git 仓库；旧版 `..\android-location-lab` 与 `..\RouteReplay` 未改动）。
- **新运行版本**：`..\RouteReplay-Next-Runtime`（入口 `Start.cmd`，版本 `0.9.0`）；数据在 `data\`，已复制 `profile_a` / `profile_b` 配置及实例 15/16 绑定，任务状态已重置为 idle。
- **界面改动（0.9.0）**：
  - 进入前模式门：仅「启动模拟模式」「调试配置模式」两个选项。
  - 启动模拟模式：不提供参数修改，仅显示只读参数摘要、批量启动、运行状态与实时监视。
  - 调试配置模式：仅编辑配置参数，不显示运行控制。
  - 两模式右下角固定模式切换按钮；模拟运行中（busy/动作/批量请求）禁止切换到调试配置，调试编辑同时锁定。
  - 配置下拉选择即直接打开（同步保存当前调试配置），移除「打开所选配置」按钮。
  - 移除旧三枚 Android 15 诊断按钮及其说明；「Android 12 实例」显示改为「Android实例」；选择框直接显示上次使用实例（如 `15 · profile_a`）。
  - 默认值：体育应用版本 `1.2.1`、目标公里数 `2.1`、配速 `4:10`（输入格式 分:秒 / km）。
  - 实时监视 UI 优化：状态色边卡片、摘要条、可展开详情、展开状态与诊断日志刷新保持。
- **MuMu 实例命名**：现有实例 15→`profile_a`、16→`profile_b`；新建 MuMu 实例时自动按当前配置名执行 `rename --name <配置名>`。
- **启动窗口**：`.\Start.cmd` 调用运行版的 `launch.py`，以 Chrome/Edge 独立应用窗口（`--app` + 独立 `user-data-dir`，无标签栏/地址栏）打开控制台。
- **桌面图标**：`assets\route-replay.ico`（由 `assets\route-replay.png` 生成多尺寸 .ico）；桌面快捷方式 `路线回放.lnk` 指向 `pythonw.exe` + `launch.py`，无控制台黑窗。
- **窗口/标题图标**：`desktop/favicon.ico`、`desktop/icon.png` 由 `/favicon.ico`、`/icon.png` 提供；页面标题头与模式门标题均内嵌该图标，Chrome/Edge 独立窗口与任务栏使用 favicon。
- **修复（pythonw 启动）**：桌面快捷方式用 pythonw 启动时，服务/桥接曾继承 pythonw，PowerShell 不等它结束即报「MuMu relay stopped with an error.」；`launch.py` 启动服务与 `core.command_environment` 提供 `ROUTE_PYTHON` 时统一改为同目录 `python.exe`。
- **验证**：Python `145` 项通过（`1` skip）；`node test\test_panel.cjs` 通过；headless Chrome 核对模式门 / 模拟 / 调试三视图。
- **说明**：默认 `default` 为程序内置空白配置；旧版 0.8.19 保留原样。
