"""Authenticated course queries and explicit attendance submissions."""

import logging
import re
import time
import uuid
from datetime import UTC
from typing import Any

import requests

from .api_errors import error_evidence, rejection_message
from .diagnostics import record as diagnostic
from .errors import (
    AuthenticationExpired,
    CheckinRejected,
    PermissionDenied,
    ProtocolError,
    SubmissionUncertain,
    TemporaryError,
)
from .gps import Coordinates
from .models import SIGNED, AttendanceProgress, Rollcall, active_rollcalls, attendance_progress
from .network import configure_direct_session

BASE_URL = "https://courses.zju.edu.cn"
LOGGER = logging.getLogger(__name__)


def api_id(value: str | None) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
        raise ProtocolError("签到记录缺少有效的课程或活动编号。")
    return value


def number_code(value: Any) -> str | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        value = str(value).zfill(4)
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4,8}", value):
        return value
    return None


class CoursesClient:
    def __init__(self, session: requests.Session, timeout: float = 15):
        self.session = configure_direct_session(session)
        self.timeout = timeout
        self.device_id = str(uuid.uuid4())
        self._student_id: str | None = None

    def get_json(self, path: str, params: dict | None = None) -> Any:
        # No caller-supplied origins and no automatic API redirects to login HTML.
        if path not in {
            "/api/profile",
            "/api/radar/rollcalls",
            "/api/timetable_rollcalls",
        } and not (
            re.fullmatch(r"/api/rollcall/[0-9]+/student_rollcalls", path)
            or re.fullmatch(r"/api/course/[0-9]+/student/[0-9]+/rollcalls", path)
        ):
            raise ValueError("Unsupported read-only API path")
        options = {"params": params} if params is not None else {}
        try:
            response = self.session.get(
                BASE_URL + path,
                timeout=self.timeout,
                allow_redirects=False,
                headers={"Accept": "application/json"},
                **options,
            )
        except requests.RequestException as exc:
            diagnostic("network_error", error=exc)
            raise TemporaryError("直连请求失败，请检查网络或校园网连接。") from exc
        channel = (
            "profile"
            if path == "/api/profile"
            else "discovery"
            if path == "/api/radar/rollcalls"
            else "timetable"
            if path == "/api/timetable_rollcalls"
            else "own_status"
            if path.startswith("/api/course/")
            else "detail"
        )
        diagnostic("http_response", channel=channel, http_status=response.status_code)
        return self._read_response(response)

    @staticmethod
    def _read_response(
        response: requests.Response,
        submitting: bool = False,
        gps: bool = False,
        activity: str | None = None,
    ) -> Any:
        try:
            if response.status_code in {301, 302, 303, 307, 308, 401}:
                raise AuthenticationExpired("登录会话已失效，请重新运行并登录。")
            if response.status_code == 403:
                raise PermissionDenied("接口访问被拒绝（403），请检查账号权限或登录状态。")
            if response.status_code == 429 or response.status_code >= 500:
                if submitting:
                    raise SubmissionUncertain(
                        "提交结果不确定，正在回查本人状态，不会自动重复提交。"
                    )
                raise TemporaryError(f"服务暂时不可用（HTTP {response.status_code}）。")
            if response.status_code != 200 and not (
                submitting and response.status_code in {400, 409, 422}
            ):
                if submitting:
                    raise CheckinRejected(
                        f"签到提交被拒绝（HTTP {response.status_code}），请核对活动状态。"
                    )
                raise ProtocolError(f"接口请求失败（HTTP {response.status_code}）。")
            if "json" not in response.headers.get("content-type", "").lower():
                if submitting:
                    diagnostic(
                        "submission_response",
                        activity=activity,
                        channel="gps" if gps else "number",
                        http_status=response.status_code,
                        api_error_state="non_json",
                        api_error_source="none",
                    )
                    raise SubmissionUncertain("提交响应无法识别，正在回查本人状态。")
                raise AuthenticationExpired("接口未返回 JSON，可能已退出登录。")
            try:
                payload = response.json()
            except ValueError as exc:
                if submitting:
                    diagnostic(
                        "submission_response",
                        activity=activity,
                        channel="gps" if gps else "number",
                        http_status=response.status_code,
                        api_error_state="invalid_json",
                        api_error_source="none",
                    )
                    raise SubmissionUncertain("提交响应无法解析，正在回查本人状态。") from exc
                raise ProtocolError("接口返回了无效 JSON。") from exc
            code, code_state, code_source = error_evidence(payload)
            if submitting:
                diagnostic(
                    "submission_response",
                    activity=activity,
                    channel="gps" if gps else "number",
                    http_status=response.status_code,
                    api_error_code=code,
                    api_error_state=code_state,
                    api_error_source=code_source,
                )
            if (
                response.status_code != 200
                or (
                    isinstance(payload, dict)
                    and (payload.get("error_code") or payload.get("success") is False)
                )
                or (submitting and code_state != "missing")
            ):
                if submitting:
                    raise CheckinRejected(rejection_message(response.status_code, code, gps))
                raise ProtocolError("接口返回业务错误，请核对平台接口。")
            return payload
        finally:
            response.close()

    def profile(self) -> dict:
        payload = self.get_json("/api/profile")
        if not isinstance(payload, dict) or not payload.get("id"):
            raise AuthenticationExpired("尚未取得有效的学在浙大登录会话。")
        self._student_id = api_id(str(payload["id"]))
        return payload

    def rollcalls(self) -> list[Rollcall]:
        return active_rollcalls(self.get_json("/api/radar/rollcalls"))

    def attendance_progress(self, record: Rollcall) -> AttendanceProgress | None:
        try:
            rid = api_id(record.id)
            api_id(record.course_id)
            return attendance_progress(self.get_json(f"/api/rollcall/{rid}/student_rollcalls"))
        except (PermissionDenied, ProtocolError, TemporaryError) as exc:
            diagnostic("channel_error", channel="detail", error=exc)
            # Unavailable roster data releases the gate; submission uses the
            # controller's best-effort prechecks and still verifies afterwards.
            return None

    def fresh_number(self, record: Rollcall) -> Rollcall | None:
        return self._fresh(record, "数字")

    def fresh_gps(self, record: Rollcall) -> Rollcall | None:
        return self._fresh(record, "GPS")

    def _fresh(self, record: Rollcall, kind: str) -> Rollcall | None:
        """Recheck after the user's potentially long wait before any write."""
        api_id(record.id)
        api_id(record.course_id)
        return next(
            (
                rc
                for rc in self.rollcalls()
                if rc.id == record.id and rc.course_id == record.course_id and rc.kind == kind
            ),
            None,
        )

    def read_number_code(self, record: Rollcall) -> str | None:
        rid = api_id(record.id)
        try:
            detail = self.get_json(f"/api/rollcall/{rid}/student_rollcalls")
            if isinstance(detail, dict) and (code := number_code(detail.get("number_code"))):
                diagnostic("code_available", activity=rid, channel="detail")
                LOGGER.info("数字码已从点名详情通道获取（活动 %s）。", rid)
                return code
        except Exception as exc:
            diagnostic("channel_error", channel="detail", error=exc)
            LOGGER.warning("点名详情取码通道不可用，尝试课表日期通道（活动 %s）。", rid)
        if record.course_id is None or record.started_at is None:
            return None
        try:
            payload = self.get_json(
                "/api/timetable_rollcalls",
                params={
                    "course_ids": api_id(record.course_id),
                    "rollcall_date": record.started_at.astimezone(UTC).date().isoformat(),
                },
            )
        except Exception as exc:
            diagnostic("channel_error", channel="timetable", error=exc)
            LOGGER.warning("课表日期取码通道不可用（活动 %s）。", rid)
            return None
        items = payload.get("rollcalls", []) if isinstance(payload, dict) else []
        if not isinstance(items, list):
            return None
        for item in items:
            if isinstance(item, dict) and str(item.get("id")) == rid:
                code = number_code(item.get("number_code"))
                if code is not None:
                    diagnostic("code_available", activity=rid, channel="timetable")
                    LOGGER.info("数字码已从课表日期通道获取（活动 %s）。", rid)
                return code
        return None

    def my_rollcall_status(self, record: Rollcall) -> str | None:
        cid, rid = api_id(record.course_id), api_id(record.id)
        if self._student_id is None:
            self.profile()
        path = f"/api/course/{cid}/student/{self._student_id}/rollcalls"
        # Some deployments omit the active record from course history. In that
        # case read the live discovery response, whose status is also personal.
        for page in range(1, 6):
            payload = self.get_json(path, params={"page": page, "page_size": 100})
            if isinstance(payload, list):
                items = payload
            elif isinstance(payload, dict):
                items = payload.get("rollcalls", payload.get("data"))
                if isinstance(items, dict):
                    items = items.get("rollcalls")
            else:
                items = None
            if not isinstance(items, list):
                diagnostic("own_status", source="course", reason="unsupported_shape")
                break
            matches = [item for item in items if self._matches_rollcall(item, rid)]
            if matches:
                status = self._personal_status(matches, record, "course")
                if status is not None:
                    return status
                # Missing fields can be recovered through discovery; conflicting
                # explicit personal states must not become permission to submit.
                if any(isinstance(item.get("status"), str) for item in matches):
                    return None
            if len(items) < 100:
                break
        diagnostic("own_status", source="course", reason="missing_record", activity=rid)
        payload = self.get_json("/api/radar/rollcalls")
        items = payload.get("rollcalls") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            diagnostic("own_status", source="radar", reason="unsupported_shape", activity=rid)
            return None
        matches = [
            item
            for item in items
            if self._matches_rollcall(item, rid) and str(item.get("course_id")) == cid
        ]
        return self._personal_status(matches, record, "radar")

    @staticmethod
    def _matches_rollcall(item: Any, rid: str) -> bool:
        if not isinstance(item, dict):
            return False
        nested = item.get("rollcall")
        identifier = item.get("rollcall_id")
        if identifier is None and isinstance(nested, dict):
            identifier = nested.get("id")
        if identifier is None:
            identifier = item.get("id")
        return not isinstance(identifier, bool) and str(identifier) == rid

    @staticmethod
    def _personal_status(items: list[dict], record: Rollcall, source: str) -> str | None:
        statuses = [
            item["status"].strip().lower()
            for item in items
            if isinstance(item.get("status"), str) and item["status"].strip()
        ]
        reason = "matched" if statuses else "missing_status" if items else "missing_record"
        if len(set(statuses)) > 1:
            reason = "conflicting_records"
        status = statuses[0] if statuses and reason == "matched" else None
        diagnostic("own_status", activity=record.id, source=source, reason=reason, status=status)
        return status

    def submit_number(self, record: Rollcall, code: str) -> None:
        rid = api_id(record.id)
        api_id(record.course_id)
        if record.kind != "数字" or number_code(code) is None:
            raise ProtocolError("仅支持提交有效的数字签到码。")
        try:
            response = self.session.put(
                f"{BASE_URL}/api/rollcall/{rid}/answer_number_rollcall",
                json={"deviceId": self.device_id, "numberCode": code},
                timeout=self.timeout,
                allow_redirects=False,
                headers={"Accept": "application/json"},
            )
        except requests.RequestException as exc:
            raise SubmissionUncertain("提交连接中断，正在回查本人状态，不会自动重复提交。") from exc
        diagnostic("http_response", channel="number", http_status=response.status_code)
        self._read_response(response, submitting=True, activity=rid)

    def submit_gps(
        self, record: Rollcall, coordinates: Coordinates, accuracy: float = 35.0
    ) -> None:
        """Submit the configured location once; never require or infer a distance."""
        rid = api_id(record.id)
        api_id(record.course_id)
        if record.kind != "GPS":
            raise ProtocolError("仅支持向 GPS 活动提交定位。")
        if (
            isinstance(accuracy, bool)
            or not isinstance(accuracy, (int, float))
            or not 0 < accuracy <= 10000
        ):
            raise ProtocolError("GPS 精度字段无效，请核对 config.toml。")
        try:
            response = self.session.put(
                f"{BASE_URL}/api/rollcall/{rid}/answer",
                params={"api_version": "1.1.2"},
                json={
                    "deviceId": self.device_id,
                    "latitude": coordinates.latitude,
                    "longitude": coordinates.longitude,
                    "accuracy": accuracy,
                    "altitude": None,
                    "altitudeAccuracy": None,
                    "heading": None,
                    "speed": None,
                },
                timeout=self.timeout,
                allow_redirects=False,
                headers={"Accept": "application/json"},
            )
        except requests.RequestException as exc:
            raise SubmissionUncertain(
                "GPS 提交连接中断，正在回查本人状态，不会继续定位请求。"
            ) from exc
        diagnostic("http_response", channel="gps", http_status=response.status_code)
        self._read_response(response, submitting=True, gps=True, activity=rid)

    def verify_attendance(self, record: Rollcall) -> bool:
        for attempt in range(3):
            if self.my_rollcall_status(record) in SIGNED:
                return True
            if attempt < 2:
                time.sleep(0.4)
        return False
