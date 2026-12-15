"""Describe launch permissions without changing tokens or process permissions."""
import os


def runtime_context():
    if os.name != 'nt':
        return {'restricted': False}
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    security=ctypes.WinDLL('advapi32',use_last_error=True)
    kernel.GetCurrentProcess.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    security.OpenProcessToken.argtypes=[wintypes.HANDLE,wintypes.DWORD,ctypes.POINTER(wintypes.HANDLE)]
    security.IsTokenRestricted.argtypes=[wintypes.HANDLE]
    security.IsTokenRestricted.restype=wintypes.BOOL
    token=wintypes.HANDLE()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(),8,ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return {'restricted':bool(security.IsTokenRestricted(token))}
    finally:
        kernel.CloseHandle(token)


def require_desktop_context():
    if runtime_context()['restricted']:
        raise RuntimeError('控制台后台运行在受限执行环境中，无法连接 MuMu 定位进程。请退出控制台后，在 Windows 桌面双击 E:\\work\\RouteReplay\\Start.cmd 重新打开；无需更改 MuMu 权限或安全设置。尚未启动登录、适配或回放。')
