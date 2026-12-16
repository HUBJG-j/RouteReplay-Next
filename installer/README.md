# 1.0.1 安装包构建

`build-installer.py` 会把现有的完整版本目录（含便携 Python、Frida 16/17、APK、compat）与最新 `desktop/` 源码组合，生成单个 `RouteReplay-1.0.1-Setup.exe`。

## 依赖

- 本机已构建的版本目录，例如 `..\RouteReplay-Next-Runtime\versions\0.9.0`（作为运行时与二进制来源）。
- .NET Framework 4.x 的 `csc.exe`（Windows 自带）。

## 构建

```powershell
python installer\build-installer.py --runtime "..\RouteReplay-Next-Runtime\versions\0.9.0" --version 1.0.1
```

产物：`dist\RouteReplay-1.0.1-Setup.exe` 与 `.sha256`。安装器内嵌压缩后的完整文件树，安装到用户选择的目录，创建桌面/开始菜单快捷方式与卸载项。

## 静默安装（测试/批量部署）

```powershell
RouteReplay-1.0.1-Setup.exe /S /D="D:\Apps\RouteReplay" /NOLAUNCH
```

- `/S`：静默安装，不显示界面；
- `/D=...`：安装目录；
- `/NOICON`：不创建或覆盖快捷方式（测试时使用）；
- `/NOLAUNCH`：安装后不自动启动。

静默安装失败时会把错误写入 `%TEMP%\RouteReplaySetup-error.txt`。

## 说明

安装器不包含个人配置或账号数据；`data\` 在安装目录下首次创建，升级安装不会覆盖已有 `data\`。
