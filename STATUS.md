# RouteReplay 1.1.0 状态卡

- **版本**：1.1.0（完整公开版）。源码仓库：`HUBJG-j/RouteReplay-Next`（main 分支，公开）。
- **安装包**：`dist/RouteReplay-1.1.0-Setup.exe`（单文件安装器，内嵌完整运行时、APK、便携 Python、Frida 16/17 与教程）。
- **1.1.0 新增**：完成日历。按天统计每个账号的完整完成次数（仅 `end/done` 结束确认成功计数），支持日期明细、月份合计、账号合计、翻月；历史自动从各配置 `diagnostics.jsonl` 汇总回填，新增完成自动更新。
- **保留修复**：1.0.3 启动适配就绪竞态（zygote64/AMS/网络稳定）；1.0.2 relay 后台定位与 WAIT 保活。
- **验证**：Python 166 项通过（1 skip）；面板回归通过（含日历）；本机安装启动与日历 API 核对通过。
- **核心边界**：不自动登录/同意协议/提交；起跑命令可能已发送或状态未知时保留实例；helper 注入失败有限重试，连续 attach 杀目标时仅在未起跑且流程自有实例下自动冷重启一次。
- **构建**：`python installer/build-installer.py --runtime <完整版本目录> --version 1.1.0`；详见 `installer/README.md`。
- **文档**：`使用教程.md`、`README.md`、`Release-1.1.0.md`。
- **公开仓库注意**：不得提交 `data/`、账号凭据、host token、模拟器镜像或 >45MB 安装产物；安装器仅作为 GitHub Release 资产发布。
