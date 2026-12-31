"""Protocol client profiles for the supported HUST sports app versions."""
from dataclasses import dataclass

@dataclass(frozen=True)
class VersionProfile:
    version: str
    label: str
    sensor_hz: int
    user_agent: str
    phone_version: str


DEFAULT_SERVER_URL = "https://petzjk.hust.edu.cn/cgapp-server"

VERSION_PROFILES = {
    "1.1.0": VersionProfile(
        version="1.1.0",
        label="1.1.0 旧版",
        sensor_hz=20,
        user_agent="hzkjapp/1.1.0(Linux;Android 15;OnePlus/TP1A.220905.001)",
        phone_version="PJE110,35,15|1.1.0",
    ),
    "1.2.1": VersionProfile(
        version="1.2.1",
        label="1.2.1 学校新版",
        sensor_hz=20,
        user_agent="hzkjapp/1.2.1(Linux;Android 15;OnePlus/TP1A.220905.001)",
        phone_version="PJE110,35,15|1.2.1",
    ),
}


def profile_for(version):
    try:
        return VERSION_PROFILES[version]
    except KeyError:
        raise ValueError("协议模式不支持该体育应用版本：" + str(version)) from None
