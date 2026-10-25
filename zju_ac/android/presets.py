"""Read-only presets and GCJ-02 conversion without importing the main application."""

import math
import re
from pathlib import Path


def point(longitude, latitude, system="gcj02"):
    try:
        lon, lat = float(longitude), float(latitude)
    except (ValueError, TypeError) as exc:
        raise ValueError("请输入有效经纬度。") from exc
    if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("经度范围为 -180～180，纬度范围为 -90～90。")
    if system == "wgs84":
        return lon, lat
    if system != "gcj02":
        raise ValueError("请选择有效坐标系。")
    if not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271):
        return lon, lat
    # Same inverse approximation as the iPhone component; kept standalone here.
    x, y = lon - 105, lat - 35
    dlat = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    dlon = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    dlat += (20 * math.sin(6 * x * math.pi) + 20 * math.sin(2 * x * math.pi)) * 2 / 3
    dlon += (20 * math.sin(6 * x * math.pi) + 20 * math.sin(2 * x * math.pi)) * 2 / 3
    dlat += (20 * math.sin(y * math.pi) + 40 * math.sin(y * math.pi / 3)) * 2 / 3
    dlat += (160 * math.sin(y * math.pi / 12) + 320 * math.sin(y * math.pi / 30)) * 2 / 3
    dlon += (20 * math.sin(x * math.pi) + 40 * math.sin(x * math.pi / 3)) * 2 / 3
    dlon += (150 * math.sin(x * math.pi / 12) + 300 * math.sin(x * math.pi / 30)) * 2 / 3
    rad = lat * math.pi / 180
    magic = 1 - 0.00669342162296594323 * math.sin(rad) ** 2
    dlat = dlat * 180 / ((6378245 * (1 - 0.00669342162296594323)) / magic**1.5 * math.pi)
    dlon = dlon * 180 / (6378245 / math.sqrt(magic) * math.cos(rad) * math.pi)
    return lon - dlon, lat - dlat


def load(path: Path):
    if not path.exists():
        return []
    if path.stat().st_size > 256 * 1024:
        raise ValueError("地点文件过大。")
    group, result = "", []
    for number, raw in enumerate(path.read_text("utf-8-sig").splitlines(), 1):
        line = raw.strip().lstrip("# ")
        if not line or line == "---":
            continue
        if line.endswith((":", "：")):
            group = line[:-1].strip()
            continue
        match = re.fullmatch(r"([^:：]{1,80})[:：]\s*([^,，]+)[,，]\s*(.+)", line)
        if not match:
            raise ValueError(f"地点文件第 {number} 行格式无效。")
        name, lon, lat = match.groups()
        point(lon, lat, "wgs84")
        result.append(
            {
                "name": f"{group} · {name.strip()}" if group else name.strip(),
                "longitude": lon.strip(),
                "latitude": lat.strip(),
            }
        )
    return result
