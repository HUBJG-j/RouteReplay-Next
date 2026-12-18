# RouteReplay 1.0.3

修复 2026-12-18 22:22 启动失败的问题。

## 本次修复

- 现象：两个配置同时启动时均在“正在准备 Android 12 原生兼容层；仅重启选定实例的框架”步骤失败，报 `Android 12 Zygote 尚未就绪`；随后清理状态查询又因 `Cannot broadcast before boot completed` 失败。
- 原因：启动适配重启 Android 框架后，旧的就绪条件只检查 `service check package` 和默认网络，可能在新的 zygote64 尚未出现、Activity 服务未就绪时提前返回；紧接着检查适配是否加载时调用 `pidof zygote64` 失败。清理路径同样提前结束，导致系统仍在启动时查询状态广播。
- 修复：
  - 框架重启后同时等待 `service check package`、`service check activity`、`pidof zygote64` 和默认网络连续两次稳定（间隔 0.5 秒，最长 90 秒）；
  - `maps()` 读取兼容层加载状态时对 zygote64 短暂缺失做有限重试；
  - 新增对应单元测试覆盖“服务先可用但 zygote 尚未出现”的竞态；
  - 既有的 1.0.2 relay 后台定位、WAIT 保活修复继续保留。

## 验证

- Python 回归：163 项通过（1 项跳过）；面板回归通过；
- 本机 1.0.3 安装与启动验证；
- 说明：本次未重新起跑正式运动。

## 安装

下载 `RouteReplay-1.0.3-Setup.exe` 双击安装；升级安装会保留安装目录下的 `data\` 配置。支持 MuMu 6.8.14 / 6.8.19 / 6.8.21 / 6.8.23 的 Android 12 组件。

本软件仅供学习与授权测试；请遵守学校/课程平台规定，成绩以原平台为准。
