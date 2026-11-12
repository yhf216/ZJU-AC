import json
from unittest.mock import Mock

import pytest

from zju_ac import diagnostics
from zju_ac.api_errors import error_evidence
from zju_ac.client import CoursesClient
from zju_ac.errors import CheckinRejected, SubmissionUncertain
from zju_ac.gps import Coordinates
from zju_ac.models import Rollcall


@pytest.fixture
def recorder(tmp_path, monkeypatch):
    log = diagnostics.Recorder(tmp_path)
    monkeypatch.setattr(diagnostics, "_recorder", log)
    yield log
    log.close()


@pytest.mark.parametrize("container", ["root", "data", "result", "error"])
@pytest.mark.parametrize("status", [200, 400])
def test_rejections_preserve_code_http_status_and_source_without_private_body(
    recorder, container, status
):
    error = {"error_code": "radar_out_of_scope", "message": "SECRET-30.2-120.1"}
    body = error if container == "root" else {container: error}
    response = Mock(status_code=status, headers={"content-type": "application/json"})
    response.json.return_value = body
    with pytest.raises(CheckinRejected, match="radar_out_of_scope"):
        CoursesClient._read_response(response, submitting=True, gps=True, activity="197419")
    entry = json.loads(recorder.path.read_text("utf-8"))
    assert entry["api_error_code"] == "radar_out_of_scope"
    assert entry["api_error_source"] == container
    assert entry["http_status"] == status
    text = recorder.path.read_text("utf-8")
    assert "SECRET" not in text and "197419" not in text
    response.close.assert_called_once()


@pytest.mark.parametrize(
    "payload,state",
    [
        ({}, "missing"),
        ({"error_code": "SECRET_COOKIE_COORDINATES"}, "unrecognized"),
        ({"error_code": "radar_30_120"}, "unrecognized"),
        ({"error_code": "https://example.com/?ticket=SECRET"}, "unrecognized"),
        ({"error_code": {"password": "SECRET"}}, "unrecognized"),
        ({"error_code": "a" * 65}, "unrecognized"),
        (
            {"error_code": "radar_out_of_scope", "data": {"error_code": "device_not_allowed"}},
            "conflicting",
        ),
    ],
)
def test_missing_unsafe_or_conflicting_evidence_does_not_leak_response_values(
    recorder, payload, state
):
    response = Mock(status_code=400, headers={"content-type": "application/json"})
    response.json.return_value = payload
    with pytest.raises(CheckinRejected) as raised:
        CoursesClient._read_response(response, submitting=True, gps=True)
    entry = json.loads(recorder.path.read_text("utf-8"))
    assert entry["api_error_state"] == state
    assert "api_error_code" not in entry
    assert "SECRET" not in recorder.path.read_text("utf-8")
    assert "SECRET" not in str(raised.value)


def test_nested_error_object_code_and_duplicate_evidence():
    assert error_evidence({"error": {"code": "device_not_allowed"}}) == (
        "device_not_allowed",
        "recognized",
        "error",
    )
    assert error_evidence({"error_code": "denied", "data": {"error_code": "denied"}}) == (
        "denied",
        "recognized",
        "multiple",
    )


def test_gps_http_400_records_evidence_and_sends_only_selected_location_once(recorder):
    response = Mock(status_code=400, headers={"content-type": "application/json"})
    response.json.return_value = {"error_code": "device_not_allowed", "message": "SECRET"}
    session = Mock()
    session.put.return_value = response
    client = CoursesClient(session)
    point = Coordinates(30, 120)
    with pytest.raises(CheckinRejected, match="HTTP 400，错误码：device_not_allowed"):
        client.submit_gps(Rollcall("42", "测试", "签到", "GPS", course_id="7"), point)
    session.put.assert_called_once()
    assert session.put.call_args.kwargs["json"]["latitude"] == point.latitude
    events = [json.loads(line) for line in recorder.path.read_text("utf-8").splitlines()]
    assert [event["event"] for event in events] == ["http_response", "submission_response"]
    assert events[-1]["api_error_code"] == "device_not_allowed"
    assert "SECRET" not in recorder.path.read_text("utf-8")


@pytest.mark.parametrize("invalid_json", [False, True])
def test_unreadable_response_keeps_result_uncertain_with_diagnostic_reason(recorder, invalid_json):
    response = Mock(
        status_code=400,
        headers={"content-type": "application/json" if invalid_json else "text/html"},
    )
    response.json.side_effect = ValueError("SECRET")
    with pytest.raises(SubmissionUncertain):
        CoursesClient._read_response(response, submitting=True, gps=True)
    entry = json.loads(recorder.path.read_text("utf-8"))
    assert entry["api_error_state"] == ("invalid_json" if invalid_json else "non_json")
    response.close.assert_called_once()


def test_diagnostics_validate_error_fields_independently(recorder):
    diagnostics.record(
        "submission_response",
        api_error_code="SECRET-30-120",
        api_error_state="SECRET",
        api_error_source="SECRET",
    )
    text = recorder.path.read_text("utf-8")
    assert "SECRET" not in text
    assert "api_error_code" not in text
