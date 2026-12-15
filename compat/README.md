# 启动适配包（Android 15 实例 7，仅启动）

本目录配套 mumu/startup_compat.py 与桌面端 POST /api/latest-compat（0.8.7）。
目标只有一个：让已安装的官方 1.2.1 在 Android 15.0 实例 7 上启动到协议/登录页。
它不是定位/路线桥，也不做 GNSS 或传感器注入。

## 范围（重要）

- 仅支持 MuMu 实例 7：created_timestamp=1796441812482041、Android 15.0、adb 127.0.0.1:16608。
  任一字段不符即拒绝，不会就近匹配其他实例。
- 原 Android 12 GNSS/路线桥未移植：mumu/gnss.js 的 libRenderer.dll 偏移、
  mumu/renderer-builds.json 的 renderer hash、mumu/relay.py 的 android_version==12 门禁、
  desktop/core.py 的 Android 12 门禁都保持原样。启动 shim 只修 libnb native-bridge 启动，
  不提供定位/传感器能力，不得称为 Android 15 路线支持。
- 1.2.1 的应用限制已解除，但完整路线由用户实测；本包只覆盖启动到协议/登录页。
- 不安装 APK、不点协议、不登录、不起跑、不 force-stop、不自动重试。

## 文件与固定校验

| 文件 | 说明 |
| --- | --- |
| shim/libmumucompat.so | 已验收候选，14,776 B，SHA-256 4df66aae...b363a3 |
| final-candidate.json | 候选 hash 与字节数 |
| safety_common.py | 实例守卫、ADB 通道、独占锁、普通 uid 恢复 |
| manage_test_shim.py | 应用/回滚 shim 的受控执行器 |

硬编码 hash 锁（任一不符即拒绝修改）：

- 原版 libnb.so：1afe5094...683a
- libhoudini.so：b0132bc4...4d
- 官方 APK 1.2.1：f2a2b88c...0590

apply/launch 在读取状态后、任何 already_running/已适配短路之前强制校验 APK 的
SHA-256 与 versionName=1.2.1；不一致返回 apk_mismatch(21) 且不做任何修改。
revoke 不校验 APK，仍允许恢复已知桥。

恢复路径按普通 uid（2000）复制回原 libnb.so，不依赖常驻 root 服务；
唯一例外是应用/回滚时由 manage_test_shim 按既有流程临时取得所需权限。

## 操作

| action | 行为 |
| --- | --- |
| status | 只读：实例/适配/应用状态；不 root、不重启、不 force-stop |
| apply | APK 须与 1.2.1 hash+version 一致；应用已验收 shim；应用运行时拒绝；只重启 Android framework，不启动应用 |
| launch（open） | APK 须与 1.2.1 hash+version 一致；原版时先自动 apply（应用须关闭），再 am start 已安装 1.2.1；已适配时只启动；已运行时只读返回，不 force-stop、不重启 |
| revoke（restore） | 应用运行时拒绝；恢复原 libnb 并重启 framework |
| doctor | 离线自检：文件/hash/实例守卫/CLI 契约，不触设备 |

apply/revoke 的 ADB 传输策略：

- 36/36：已实测路径，允许部署命令。
- 41/41：仅当客户端确实为本机 MuMu 自带 adb（MuMu 安装目录/nx_main/adb.exe，经 mumu_home
  探测、可用 MUMU_HOME 指定；解析路径完全一致且版本 1.0.41）并且 server 协议精确为 41 时
  允许；命令与 36/36 相同，但未在本机实机验证，由用户测试。
- 每次 adb 调用都先 raw host:version 校验当前 server 协议，再选匹配客户端；从不 kill/restart/替换已在运行的 server。仅当 127.0.0.1:5037 完全未监听且显式执行 apply/launch/revoke 时，才用本机已验证客户端（优先 36，其次 MuMu 官方 1.0.41）执行 start-server。
- 其他协议或不匹配/非 MuMu 官方 41 客户端：只读提示并拒绝 mutation，不猜命令偏移。

原控制台/Host-Action/GNSS 合法使用 MuMu 自带 adb 1.0.41 会把全局 server 变成 41；
上述 41/41 放行正是为了让同一安装包的新版入口在其后仍可用。launch 允许只读与启动，
不做 apply/rollback 之外的重启。

## root 生命周期（apply/revoke）

- 在现有独占测试锁内：尝试 adb root 前即标记“需要清理”，确认 uid=0 后运行
  manage_test_shim.py，finally 始终尽力 adb unroot 并再次确认 uid=2000；
  adb root 已生效但身份轮询超时时同样会 unroot。
- manager 失败保留原始错误；unroot 或 uid 复核失败按失败上报，不会把成功写进结果。
- 该流程只包住 manager 调用；status/launch 不切换 root。

## HTTP 接口（0.8.7）

POST /api/latest-compat
Authorization: Bearer <token>
Content-Type: application/json

body 只允许一个字段：{"action": "open"}、{"action": "restore"} 或 {"action": "status"}。

- 附带 path、serial、instance 等额外字段直接 400；非法 action 直接 400。
  服务端不读取客户端路径、serial 或实例号。
- 固定 sys.executable + <root>/mumu/startup_compat.py + 固定参数：
  open -> launch --start-vm，restore -> revoke，status -> status。
- 同步执行，上限 600 秒；客户端断开不中断已经开始的 apply/rollback（服务端同步跑完）。
- 响应固定 {ok, message, result}：模块 exit 0 -> HTTP 200；模块业务失败 -> 409
  （body 仍含 message/result/code）；超时 504；无法启动脚本 500；输出不是 JSON 502。
- 沿用现有 token + 同源校验，不放宽认证。

## CLI 与退出码

python mumu/startup_compat.py {capabilities|status|apply|launch|revoke|doctor} [--start-vm]

needs_apply/needs_reapply=10、instance_stopped=11、app_running=12、transport_mismatch=13、
apk_missing=14、unknown_bridge=15、launch_failed=16、apply_failed=17、busy=18、
apk_mismatch=21，其余失败 1。

## 静态验证与未验证项

已做：py_compile、doctor 离线自检、/api/latest-compat 路由 mock（固定 argv/超时/错误码）、
36/36 与官方 41/41 传输策略 mock（精确匹配、非官方客户端拒绝、其他协议拒绝、-P/serial 固定）。
未做（本轮禁设备操作）：status/launch/apply/revoke 的实例端到端；应用协议页、登录、
起跑与坐标表现由用户点击实测。