# RouteReplay（路线回放）1.0.0

Windows 电脑端控制台：在本机 MuMu 模拟器的 Android 12 实例中，通过定位中继与兼容辅助完成路线回放、自动开始/结束运动确认与批量运行。

## 下载安装

1. 打开 [Releases](https://github.com/HUBJG-j/RouteReplay-Next/releases) 下载 `RouteReplay-1.0.0-Setup.exe`。
2. 双击安装，选择安装目录（默认 `%LOCALAPPDATA%\Programs\RouteReplay`）。
3. 安装完成后双击桌面「路线回放」。

安装包自带便携 Python、Frida 16/17、Android 12 启动适配和 APK，不需要另外安装 Python 或 Node.js；MuMu 模拟器需要自行准备。

完整操作、参数解释、自动恢复机制和常见问题请阅读：[使用教程.md](使用教程.md)。

## 主要功能

- **两种模式**：启动模拟模式只运行、参数只读；调试配置模式只编辑，运行中自动锁定配置修改。
- **多配置隔离**：每个配置绑定独立实例，支持批量勾选启动和实时监视。
- **自动流程**：Android 12 启动适配、APK 检查、登录首页等待、定位授权、中继/辅助 Ready、路线起跑、结束确认。
- **自动恢复**：helper 注入失败有限重试、连续 attach 失败自动冷重启实例一次、数据获取失败页重试、relay 定位命令重试、ADB 状态查询重试。
- **安全边界**：不自动登录、不自动同意协议、不自动重复起跑/提交；状态不确定时保留实例并要求人工确认。

## 版本要求与限制

- MuMu 模拟器 6.8.21（兼容 6.8.19/6.8.21 的 Android 12 组件）。
- 路线回放仅支持 Android 12 实例；Android 15 实例不在回放支持范围内。
- 体育应用默认 1.2.1（同时保留 1.1.0 选项）。

## 开发与测试

源码库需要本机已安装 MuMu 和便携 Python 进行端到端测试。Python 回归（路径按本机实际调整）：

```bat
python -B -m unittest discover -s test -p "test_*.py"
node test\test_panel.cjs
```

安装包由 `installer/` 下的安装器源码与打包脚本生成，详见 [installer/README.md](installer/README.md)。

## 合规声明

本软件仅供在自己拥有或获得授权的设备、账号和课程中学习与测试使用。请遵守学校/课程平台规定；成绩是否有效由原平台决定，软件不保证计入或通过检测，也不提供任何账号密码或提交服务。

## 历史版本说明

0.8.x / 0.9.0 的历史改动保留在仓库中的 `Release-*.md` 与 `docs/` 相关文件中。
