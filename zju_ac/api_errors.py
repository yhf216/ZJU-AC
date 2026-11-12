"""Bounded symbolic API error evidence without response text or private values."""

import re
from typing import Any


def symbolic_error_code(value: Any) -> str | None:
    # Limit error-code fields to lowercase symbolic identifiers. Exclude digits
    # (codes/coordinates/accounts), markup, URLs and whitespace.
    if isinstance(value, str) and re.fullmatch(r"[a-z][a-z_]{1,63}", value):
        return value
    return None


def error_evidence(payload: Any) -> tuple[str | None, str, str]:
    if not isinstance(payload, dict):
        return None, "missing", "none"
    containers = [("root", payload)]
    containers += [
        (name, payload[name])
        for name in ("data", "result", "error")
        if isinstance(payload.get(name), dict)
    ]
    found = []
    for source, value in containers:
        code = value.get("error_code")
        if source == "error" and not code:
            code = value.get("code")
        if code:
            found.append((source, symbolic_error_code(code)))
    if not found:
        return None, "missing", "none"
    if any(code is None for _, code in found):
        return None, "unrecognized", "multiple" if len(found) > 1 else found[0][0]
    if len({code for _, code in found}) > 1:
        return None, "conflicting", "multiple"
    return found[0][1], "recognized", "multiple" if len(found) > 1 else found[0][0]


def rejection_message(status: int, code: str | None, gps: bool) -> str:
    evidence = f"HTTP {status}" + (f"，错误码：{code}" if code else "，未取得可识别的业务错误码")
    if gps and code == "radar_out_of_scope":
        return f"GPS 位置超出签到范围（{evidence}），请核对所选签到地点或 config.toml。"
    return f"服务端拒绝签到（{evidence}），请核对签到要求、设备限制及活动状态。"
