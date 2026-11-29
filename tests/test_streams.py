"""The tap against a mocked WhatConverts API: what it asks for and what it sends."""

from __future__ import annotations

import base64
import io
import json
import logging
from contextlib import redirect_stdout
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import requests_mock

from tap_whatconverts.client import date_windows, json_text, number, request_failure
from tap_whatconverts.tap import TapWhatConverts

API = "https://app.whatconverts.com/api/v1"
TOKEN = "tok-123"  # noqa: S105
SECRET = "sekret-456"  # noqa: S105
CONFIG = {"api_key": TOKEN, "secret_key": SECRET}


def _run(config: dict, state: dict | None = None) -> list[dict]:
    tap = TapWhatConverts(config={**CONFIG, **config}, state=state or {})
    out = io.StringIO()
    with redirect_stdout(out):
        tap.sync_all()
    return [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]


def _records(messages: list[dict], stream: str) -> list[dict]:
    return [m["record"] for m in messages if m["type"] == "RECORD" and m["stream"] == stream]


def _q(request) -> dict:  # noqa: ANN001
    return {k: v[0] for k, v in parse_qs(urlparse(request.url).query).items()}


LEAD = {
    "account_id": 111,
    "account": "One",
    "profile_id": 901,
    "profile": "One site",
    "lead_id": 5001,
    "lead_type": "Phone Call",
    "date_created": "2026-11-20T10:00:00Z",
    "last_updated": "2026-11-21T10:00:00Z",
    "quote_value": None,
    "sales_value": 1250.5,
    "spam": False,
    "duplicate": True,
    "lead_analysis": [],
    "additional_fields": {"Service Type": "Repair"},
    "mapped_fields": {},
    "custom_fields": [],
    "tracking_number": "+13173508867",
    "call_duration_seconds": 63,
}


def _mock_api(m: requests_mock.Mocker) -> None:
    m.get(
        f"{API}/accounts",
        [
            {"json": {"page_number": 1, "total_pages": 2, "accounts": [{"account_id": 111, "account_name": "One", "date_created": "2025-01-01T00:00:00Z", "profiles": [{"profile_id": 901}]}]}},
            {"json": {"page_number": 2, "total_pages": 2, "accounts": [{"account_id": 222, "account_name": "Two", "date_created": "2025-01-01T00:00:00Z", "profiles": []}]}},
        ],
    )
    for aid in (111, 222):
        m.get(f"{API}/accounts/{aid}/profiles", json={"page_number": 1, "total_pages": 1, "profiles": [{"profile_id": aid * 10, "profile_name": "P", "date_created": "2025-01-01T00:00:00Z"}]})
    m.get(f"{API}/leads", json={"page_number": 1, "total_pages": 1, "leads": [LEAD]})
    m.get(
        f"{API}/tracking/numbers",
        [
            {"json": {"page_number": 1, "total_pages": 2, "numbers": [{"phone_number_id": 1, "account_id": 111, "swap_number": 3177454526}]}},
            {"json": {"page_number": 2, "total_pages": 2, "numbers": [{"phone_number_id": 2, "account_id": 111}]}},
        ],
    )
    m.get(f"{API}/tracking/forms", json={"page_number": 1, "total_pages": 1, "forms": [{"form_id": 7, "account_id": 111, "form_name": "Contact"}]})


def test_sync_reads_every_stream_per_account():
    with requests_mock.Mocker() as m:
        _mock_api(m)
        messages = _run({"start_date": "2026-11-01T00:00:00Z", "end_date": "2026-11-25T00:00:00Z", "account_ids": ["111"]})
        history = m.request_history

    assert [a["account_id"] for a in _records(messages, "whatconverts_accounts")] == ["111"]
    assert [p["account_id"] for p in _records(messages, "whatconverts_profiles")] == ["111"]
    numbers = _records(messages, "whatconverts_tracking_phone_numbers")
    assert [n["phone_number_id"] for n in numbers] == [1, 2]
    assert numbers[0]["swap_number"] == "3177454526"
    assert numbers[0]["account_id"] == "111"
    assert [f["form_id"] for f in _records(messages, "whatconverts_tracking_web_forms")] == [7]

    leads = _records(messages, "whatconverts_leads")
    assert len(leads) == 1
    lead = leads[0]
    assert lead["account_id"] == "111"
    assert lead["sales_value"] == 1250.5
    assert lead["quote_value"] is None
    assert json.loads(lead["additional_fields"]) == {"Service Type": "Repair"}
    assert lead["lead_analysis"] is None
    assert lead["custom_fields"] is None
    assert lead["mapped_fields"] is None

    # Every request is basic auth with the token and secret; none names account 222's children.
    expected = "Basic " + base64.b64encode(f"{TOKEN}:{SECRET}".encode()).decode()
    assert all(r.headers["Authorization"] == expected for r in history)
    assert not any("222" in r.url for r in history if "/accounts" not in r.path)
    leads_q = [_q(r) for r in history if r.path == "/api/v1/leads"]
    assert leads_q == [
        {"account_id": "111", "leads_per_page": "2500", "page_number": "1", "start_date": "2026-11-01", "end_date": "2026-11-25", "order": "asc"}
    ]
    numbers_q = [_q(r) for r in history if r.path == "/api/v1/tracking/numbers"]
    assert numbers_q == [
        {"account_id": "111", "numbers_per_page": "250", "page_number": "1"},
        {"account_id": "111", "numbers_per_page": "250", "page_number": "2"},
    ]
    accounts_q = [_q(r) for r in history if r.path == "/api/v1/accounts"]
    assert accounts_q[1]["page_number"] == "2"

    # The bookmark is each account's latest lead.
    state = next(m for m in reversed(messages) if m["type"] == "STATE")["value"]
    partitions = state["bookmarks"]["whatconverts_leads"]["partitions"]
    assert partitions == [{"context": {"account_id": 111}, "replication_key": "date_created", "replication_key_value": "2026-11-20T10:00:00Z"}]


def test_a_long_pull_is_cut_into_windows_the_api_takes():
    with requests_mock.Mocker() as m:
        _mock_api(m)
        _run({"start_date": "2025-01-01T00:00:00Z", "end_date": "2026-11-28T00:00:00Z", "account_ids": ["222"]})
        windows = [(q["start_date"], q["end_date"]) for q in (_q(r) for r in m.request_history if r.path == "/api/v1/leads")]
    assert windows == [("2025-01-01", "2025-12-31"), ("2026-01-01", "2026-11-28")]
    for first, last in windows:
        assert (date.fromisoformat(last) - date.fromisoformat(first)).days < 400


def test_later_runs_start_at_the_bookmark_less_the_lookback():
    state = {
        "bookmarks": {
            "whatconverts_leads": {
                "partitions": [{"context": {"account_id": 111}, "replication_key": "date_created", "replication_key_value": "2026-11-20T10:00:00Z"}]
            }
        }
    }
    with requests_mock.Mocker() as m:
        _mock_api(m)
        _run({"start_date": "2025-01-01T00:00:00Z", "lookback_days": 10, "account_ids": ["111"]}, state)
        leads_q = [_q(r) for r in m.request_history if r.path == "/api/v1/leads"]
    today = datetime.now(timezone.utc).date()
    assert leads_q[0]["start_date"] == "2026-11-10"
    assert leads_q[-1]["end_date"] == today.isoformat()


def test_a_refused_request_logs_one_request_failed_line_without_secrets(caplog):
    with requests_mock.Mocker() as m:
        _mock_api(m)
        m.get(f"{API}/leads", status_code=400, json={"error_message": "Date range exceeds the amount of days allowed.  Please use no more than 400 days."})
        with caplog.at_level(logging.ERROR), pytest.raises(Exception):  # noqa: B017, PT011
            _run({"start_date": "2026-11-01T00:00:00Z", "account_ids": ["111"]})
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("REQUEST FAILED")]
    assert len(lines) == 1
    detail = json.loads(lines[0].removeprefix("REQUEST FAILED "))
    assert detail["status"] == 400
    assert detail["account_id"] == "111"
    assert detail["stream"] == "whatconverts_leads"
    assert detail["error"].startswith("Date range exceeds")
    assert TOKEN not in lines[0] and SECRET not in lines[0]


def test_helpers():
    assert date_windows(date(2026, 1, 1), date(2026, 1, 1)) == [(date(2026, 1, 1), date(2026, 1, 1))]
    assert date_windows(date(2026, 1, 2), date(2026, 1, 1)) == []
    assert len(date_windows(date(2020, 1, 1), date(2026, 1, 1))) == 7
    assert json_text([]) is None
    assert json_text({"a": 1}) == '{"a": 1}'
    assert number("$1,200.50") == 1200.5
    assert number(None) is None
    assert number(True) is None


def test_request_failure_keeps_only_a_short_phrase():
    class R:
        status_code = 401

        @staticmethod
        def json():
            return {"error_message": "Invalid token <script>" + "x" * 300}

    detail = request_failure(R(), stream="whatconverts_accounts", window=("2026-01-01", None))
    assert "error" not in detail
    assert detail["start_date"] == "2026-01-01"
