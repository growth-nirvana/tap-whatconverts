"""REST client handling, including the WhatConvertsStream base class.

WhatConverts API v1 (https://www.whatconverts.com/api/): HTTP basic auth with an API token and
secret. A master (agency) key lists the accounts it reaches; every other request names one account
(account_id), so each child stream runs once per account.
"""

from __future__ import annotations

import decimal
import json
import re
import sys
import typing as t
from datetime import date, datetime, timedelta, timezone

from requests.auth import HTTPBasicAuth
from singer_sdk.exceptions import FatalAPIError, RetriableAPIError
from singer_sdk.helpers.jsonpath import extract_jsonpath
from singer_sdk.pagination import BaseAPIPaginator
from singer_sdk.streams import RESTStream

if sys.version_info >= (3, 12):
    from typing import override
else:
    from typing_extensions import override

if t.TYPE_CHECKING:
    import requests
    from singer_sdk.helpers.types import Context


TAP_NAME = "tap-whatconverts"
API_BASE = "https://app.whatconverts.com/api/v1"
DEFAULT_LOOKBACK_DAYS = 30
# WhatConverts refuses a leads request whose start_date..end_date spans more than 400 days
# ("Date range exceeds the amount of days allowed"): a longer pull is cut into windows.
MAX_WINDOW_DAYS = 365
# What a REQUEST FAILED line may carry from the API's error body: a short code-like phrase only.
_ERROR_CODE = re.compile(r"^[A-Za-z_][A-Za-z0-9_ .]{0,119}$")


def parse_datetime(value: t.Any) -> datetime | None:
    """A config or API date(-time) as an aware datetime (UTC when it has no zone)."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day)
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def date_windows(start: date, end: date, days: int = MAX_WINDOW_DAYS) -> list[tuple[date, date]]:
    """[start, end] (both inclusive) cut into windows of at most `days` days, oldest first."""
    windows: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        last = min(end, cursor + timedelta(days=days - 1))
        windows.append((cursor, last))
        cursor = last + timedelta(days=1)
    return windows


def json_text(value: t.Any) -> str | None:
    """A free-form object (additional_fields, lead_analysis, ...) as JSON text; empty is null.

    WhatConverts sends these as an object when set and an empty list when not.
    """
    if value is None or value in ([], {}, ""):
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, default=str)


def number(value: t.Any) -> float | None:
    """A quote or sales value as a number ("1,200.50" and "$12" too); anything else is null."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, decimal.Decimal)):
        return float(value)
    if isinstance(value, str):
        cleaned = re.sub(r"[^0-9.\-]", "", value)
        try:
            return float(cleaned) if cleaned not in ("", "-", ".") else None
        except ValueError:
            return None
    return None


def request_failure(
    response: requests.Response,
    *,
    stream: str,
    account_id: t.Any = None,
    window: tuple[t.Any, t.Any] | None = None,
) -> dict[str, t.Any]:
    """The fields of one REQUEST FAILED line: which request failed and what the API returned.

    Only fixed shapes: the tap, stream, account id, HTTP status, the window and a short error
    phrase. Never the token, the secret or the URL's query.
    """
    out: dict[str, t.Any] = {"tap": TAP_NAME, "stream": stream, "status": response.status_code}
    if account_id is not None:
        out["account_id"] = str(account_id)
    if window and window[0]:
        out["start_date"] = str(window[0])
        if window[1]:
            out["end_date"] = str(window[1])
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error_message") or body.get("error") if isinstance(body, dict) else None
    if isinstance(error, str):
        error = " ".join(error.split())
        if _ERROR_CODE.match(error):
            out["error"] = error
    return out


class PageNumberPaginator(BaseAPIPaginator[int]):
    """page_number / total_pages, as every WhatConverts list endpoint returns them."""

    def __init__(self, payload_getter: t.Callable[[requests.Response], dict]) -> None:
        super().__init__(start_value=1)
        self._payload_getter = payload_getter

    @staticmethod
    def _int(value: t.Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float, decimal.Decimal)):
            return int(value)
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None

    @override
    def get_next(self, response: requests.Response) -> int | None:
        payload = self._payload_getter(response)
        if not isinstance(payload, dict):
            return None
        page = self._int(payload.get("page_number")) or self.current_value
        total_pages = self._int(payload.get("total_pages"))
        if total_pages is None or page >= total_pages:
            return None
        return page + 1


class WhatConvertsStream(RESTStream):
    """WhatConverts stream class: basic auth, page_number pages, one account per child pass."""

    url_base = API_BASE
    # The per-page parameter of the endpoint (accounts_per_page, leads_per_page, ...) and its max.
    per_page_param = ""
    per_page = 250
    # 429 and 5xx: wait and try again, up to ~10 minutes (10,000 requests a day per key).
    backoff_max_tries = 8

    @override
    def backoff_wait_generator(self) -> t.Generator[float, None, None]:
        def waits() -> t.Generator[float, None, None]:
            wait = 5.0
            while True:
                yield min(wait, 300.0)
                wait *= 2

        return waits()

    @override
    @property
    def authenticator(self) -> HTTPBasicAuth:
        return HTTPBasicAuth(username=self.config["api_key"], password=self.config["secret_key"])

    @override
    @property
    def http_headers(self) -> dict:
        headers = {"Accept": "application/json"}
        user_agent = self.config.get("user_agent")
        if user_agent:
            headers["User-Agent"] = str(user_agent)
        return headers

    @override
    def get_new_paginator(self) -> BaseAPIPaginator | None:
        return PageNumberPaginator(payload_getter=self._payload)

    @override
    def get_url_params(self, context: Context | None, next_page_token: t.Any | None) -> dict[str, t.Any]:
        params: dict[str, t.Any] = {}
        if self.per_page_param:
            params[self.per_page_param] = self.per_page
        if context and context.get("account_id") is not None:
            params["account_id"] = context["account_id"]
        if next_page_token:
            params["page_number"] = next_page_token
        return params

    @staticmethod
    def _payload(response: requests.Response) -> dict:
        """The response's JSON, decoded once (numbers kept exact)."""
        cached = getattr(response, "_whatconverts_payload", None)
        if cached is None:
            cached = response.json(parse_float=decimal.Decimal)
            response._whatconverts_payload = cached  # type: ignore[attr-defined]  # noqa: SLF001
        return cached

    @override
    def parse_response(self, response: requests.Response) -> t.Iterable[dict]:
        yield from extract_jsonpath(self.records_jsonpath, input=self._payload(response))

    @override
    def validate_response(self, response: requests.Response) -> None:
        """Raise for a failed response, after logging one REQUEST FAILED line about it."""
        try:
            super().validate_response(response)
        except (FatalAPIError, RetriableAPIError):
            context = getattr(self, "_current_context", None) or {}
            detail = request_failure(
                response,
                stream=self.name,
                account_id=context.get("account_id") if isinstance(context, dict) else None,
                window=getattr(self, "_window", None),
            )
            # One line, no traceback: the runner reads the last REQUEST FAILED line.
            self.logger.error("REQUEST FAILED %s", json.dumps(detail, sort_keys=True))  # noqa: TRY400
            raise

    @override
    def get_records(self, context: Context | None) -> t.Iterable[dict[str, t.Any]]:
        self._current_context = context
        yield from super().get_records(context)

    @override
    def post_process(self, row: dict, context: Context | None = None) -> dict | None:
        """Every child row carries the account it was read for (WhatConverts' id, as text)."""
        if context and context.get("account_id") is not None:
            row["account_id"] = str(context["account_id"])
        elif row.get("account_id") is not None:
            row["account_id"] = str(row["account_id"])
        return row
