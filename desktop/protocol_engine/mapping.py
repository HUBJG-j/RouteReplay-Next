"""Translate RouteReplay route/pace configuration into protocol generation inputs."""
import json
import math
import random

from .upstream.hustrun.generator import build_geometry

MIN_DISTANCE_M = 2000.0
MIN_SPEED_MPS = 4.0
MAX_SPEED_MPS = 5.0
MIN_PACE_SECONDS = 200  # 3:20 / km = 5.0 m/s
MAX_PACE_SECONDS = 250  # 4:10 / km = 4.0 m/s


def _distance(a, b):
    radius = 6371000.0
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return radius * 2 * math.asin(min(1.0, math.sqrt(h)))


def _area(points):
    origin = points[0]
    scale = math.cos(math.radians(origin[0]))
    total = 0.0
    for i, a in enumerate(points):
        b = points[(i + 1) % len(points)]
        ax, ay = (a[1] - origin[1]) * scale, a[0] - origin[0]
        bx, by = (b[1] - origin[1]) * scale, b[0] - origin[0]
        total += ax * by - bx * ay
    return total


def processed_points(points, loop, direction):
    clean = []
    for p in points:
        if not clean or _distance(clean[-1], p) > 0.05:
            clean.append((float(p[0]), float(p[1])))
    if len(clean) < 2:
        raise ValueError("至少需要两个不同的路线点")
    if loop:
        if len(clean) > 2 and _distance(clean[0], clean[-1]) <= 0.05:
            clean.pop()
        if direction != 0:
            if len(clean) < 3:
                raise ValueError("选择顺逆时针需要至少三个点组成简单闭环")
            area = _area(clean)
            if abs(area) < 1e-12:
                raise ValueError("路线面积过小，无法确定顺逆时针，请调整路线或按选点顺序运行")
            clockwise = area < 0
            if clockwise != (direction == 1):
                clean[1:] = reversed(clean[1:])
        if _distance(clean[0], clean[-1]) > 0.05:
            clean.append(clean[0])
    else:
        clean.extend(reversed(clean[:-1]))
    return clean


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("配置无效")
    km = float(config.get("km", 0))
    if km * 1000 < MIN_DISTANCE_M:
        raise ValueError("协议模式目标里程至少 2.0 km（当前 %.3f km）" % km)
    pace_seconds = int(config.get("pace_seconds", 0))
    if not MIN_PACE_SECONDS <= pace_seconds <= MAX_PACE_SECONDS:
        raise ValueError("协议模式配速需在 3:20–4:10 /km 之间（当前需重新配置）")
    version = config.get("sports_version", "1.2.1")
    if version not in ("1.1.0", "1.2.1"):
        raise ValueError("协议模式不支持该体育应用版本：" + str(version))
    points = config.get("points") or []
    if len(points) < 2:
        raise ValueError("路线至少需要两个点")
    loop = bool(config.get("loop", True))
    direction = int(config.get("direction", 0))
    return processed_points(points, loop, direction)


def speed_bounds(pace_seconds):
    speed = 1000.0 / float(pace_seconds)
    low = max(MIN_SPEED_MPS, speed - 0.25)
    high = min(MAX_SPEED_MPS, speed + 0.25)
    if high - low < 0.3:
        if low <= MIN_SPEED_MPS:
            high = min(MAX_SPEED_MPS, MIN_SPEED_MPS + 0.3)
        else:
            low = max(MIN_SPEED_MPS, high - 0.3)
    low = max(MIN_SPEED_MPS, low)
    high = min(MAX_SPEED_MPS, high)
    if high - low < 0.15:
        raise ValueError("配速对应的速度范围过窄")
    return round(low, 3), round(high, 3)


def write_route(points, path):
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(points, stream, ensure_ascii=False)


def route_options(config, route_path):
    points = validate_config(config)
    geometry = build_geometry(points)
    offset = random.SystemRandom().random() * geometry.length_m if config.get("random_start", True) else 0.0
    low, high = speed_bounds(config["pace_seconds"])
    write_route(points, route_path)
    return {
        "route_path": str(route_path),
        "target_distance_m": float(config["km"]) * 1000.0,
        "min_speed_mps": low,
        "max_speed_mps": high,
        "start_offset_m": offset,
        "sensor_hz": 20,
    }
