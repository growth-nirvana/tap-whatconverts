"""Stream type classes for tap-whatconverts.

whatconverts_accounts -> (whatconverts_profiles, whatconverts_leads,
whatconverts_tracking_phone_numbers, whatconverts_tracking_web_forms), each child once per account
(account_id). Every row carries account_id, the account's id as text.
"""

from __future__ import annotations

import sys
import typing as t
from datetime import date, datetime, timedelta, timezone

from singer_sdk import typing as th
from singer_sdk.streams import RESTStream

from tap_whatconverts.client import (
    DEFAULT_LOOKBACK_DAYS,
    WhatConvertsStream,
    date_windows,
    json_text,
    number,
    parse_datetime,
)

if sys.version_info >= (3, 12):
    from typing import override
else:
    from typing_extensions import override

if t.TYPE_CHECKING:
    from singer_sdk.helpers.types import Context

ACCOUNT_ID = th.Property("account_id", th.StringType, description="The WhatConverts account's id")


class AccountsStream(WhatConvertsStream):
    """Every account the master key reaches (account_ids, when set, keeps only those)."""

    name = "whatconverts_accounts"
    path = "/accounts"
    primary_keys = ("account_id",)
    records_jsonpath = "$.accounts[*]"
    per_page_param = "accounts_per_page"

    schema = th.PropertiesList(
        ACCOUNT_ID,
        th.Property("account_name", th.StringType, description="The account's name"),
        th.Property("date_created", th.DateTimeType, description="When the account was created"),
    ).to_dict()

    @override
    def get_url_params(self, context: Context | None, next_page_token: t.Any | None) -> dict[str, t.Any]:
        params = super().get_url_params(context, next_page_token)
        params["order"] = "asc"
        return params

    def _wanted(self, record: dict) -> bool:
        ids = {str(i).strip() for i in self.config.get("account_ids") or [] if str(i).strip()}
        return not ids or str(record.get("account_id")) in ids

    @override
    def post_process(self, row: dict, context: Context | None = None) -> dict | None:
        if row.get("account_id") is None or not self._wanted(row):
            return None
        return {
            "account_id": str(row["account_id"]),
            "account_name": row.get("account_name"),
            "date_created": row.get("date_created"),
        }

    @override
    def get_child_context(self, record: dict, context: Context | None) -> dict | None:
        return {"account_id": int(record["account_id"])}


class ProfilesStream(WhatConvertsStream):
    """Each account's profiles (a profile is one tracked website or business)."""

    name = "whatconverts_profiles"
    path = "/accounts/{account_id}/profiles"
    primary_keys = ("profile_id",)
    records_jsonpath = "$.profiles[*]"
    per_page_param = "profiles_per_page"
    parent_stream_type = AccountsStream

    schema = th.PropertiesList(
        th.Property("profile_id", th.IntegerType, description="The profile's id"),
        ACCOUNT_ID,
        th.Property("profile_name", th.StringType, description="The profile's name"),
        th.Property("date_created", th.DateTimeType, description="When the profile was created"),
    ).to_dict()

    @override
    def get_url_params(self, context: Context | None, next_page_token: t.Any | None) -> dict[str, t.Any]:
        params = super().get_url_params(context, next_page_token)
        params.pop("account_id", None)  # in the path
        params["order"] = "asc"
        return params


TEXT_FIELDS = (
    "profile",
    "account",
    "user_id",
    "lead_type",
    "lead_status",
    "lead_state",
    "quotable",
    "spotted_keywords",
    "lead_source",
    "lead_medium",
    "lead_campaign",
    "lead_content",
    "lead_keyword",
    "lead_url",
    "landing_url",
    "operating_system",
    "browser",
    "device_type",
    "device_make",
    "ip_address",
    "notes",
    "contact_name",
    "contact_company_name",
    "contact_email_address",
    "contact_phone_number",
    "email_address",
    "phone_number",
    "gclid",
    "msclkid",
    "unbounce_page_id",
    "unbounce_variant_id",
    "unbounce_visitor_id",
    "salesforce_user_id",
    "roistat_visit_id",
    "hubspot_visitor_id",
    "facebook_browser_id",
    "facebook_click_id",
    "vwo_account_id",
    "vwo_experiment_id",
    "vwo_variant_id",
    "vwo_user_id",
    "google_analytics_client_id",
    "google_analytics_session_id",
    "tracking_number",
    "destination_number",
    "caller_country",
    "caller_state",
    "caller_zip",
    "caller_name",
    "caller_city",
    "caller_number",
    "call_duration",
    "answer_status",
    "call_status",
    "line_type",
    "phone_name",
    "recording",
    "play_recording",
    "voicemail",
    "play_voicemail",
    "call_transcription",
    "voicemail_transcription",
    "message",
    "form_name",
    "city",
    "state",
    "zip",
    "country",
    "chat_status",
    "event_category",
    "event_action",
    "event_label",
    "transaction_id",
    "sender_name",
    "email_subject",
    "email_message",
)
# Free-form objects (an empty list when unset): kept as JSON text.
JSON_FIELDS = ("additional_fields", "lead_analysis", "mapped_fields", "field_mappings", "custom_fields", "customer_journey")
NUMBER_FIELDS = ("quote_value", "sales_value", "transaction_tax", "transaction_shipping")


class LeadsStream(WhatConvertsStream):
    """Each account's leads (calls, forms, chats, ...), by the day they were created.

    The first sync reads from start_date; later runs from the account's bookmark less lookback_days
    (status, quote and sales values are set after the lead comes in), to end_date (default today),
    in windows the API takes (at most 400 days each).
    """

    name = "whatconverts_leads"
    path = "/leads"
    primary_keys = ("lead_id",)
    replication_key = "date_created"
    is_sorted = False
    records_jsonpath = "$.leads[*]"
    per_page_param = "leads_per_page"
    per_page = 2500
    parent_stream_type = AccountsStream

    schema = th.PropertiesList(
        th.Property("lead_id", th.IntegerType, description="The lead's id"),
        ACCOUNT_ID,
        th.Property("profile_id", th.IntegerType, description="The profile's id"),
        th.Property("date_created", th.DateTimeType, description="When the lead came in (UTC)"),
        th.Property("last_updated", th.DateTimeType, description="When the lead was last changed (UTC)"),
        th.Property("spam", th.BooleanType, description="Marked as spam"),
        th.Property("duplicate", th.BooleanType, description="A repeat of an earlier lead"),
        th.Property("lead_score", th.IntegerType, description="The lead's score"),
        th.Property("call_duration_seconds", th.IntegerType, description="The call's length in seconds"),
        *(th.Property(name, th.NumberType, description=f"The lead's {name.replace('_', ' ')}") for name in NUMBER_FIELDS),
        *(th.Property(name, th.StringType, description=f"The lead's {name.replace('_', ' ')}") for name in TEXT_FIELDS),
        *(
            th.Property(name, th.StringType, description=f"The lead's {name.replace('_', ' ')}, as JSON")
            for name in JSON_FIELDS
        ),
    ).to_dict()

    def window_dates(self, context: Context | None) -> tuple[date, date]:
        """The days to read: from start_date, or the bookmark less the lookback; to end_date."""
        now = datetime.now(timezone.utc)
        start = parse_datetime(self.config.get("start_date")) or (now - timedelta(days=DEFAULT_LOOKBACK_DAYS))
        bookmark = self.get_starting_replication_key_value(context) or self.get_context_state(context).get(
            "replication_key_value"
        )
        bookmarked = parse_datetime(bookmark) if bookmark else None
        lookback = self.config.get("lookback_days")
        lookback = DEFAULT_LOOKBACK_DAYS if lookback is None else int(lookback)
        if bookmarked is not None:
            start = max(start, bookmarked - timedelta(days=lookback))
        end = parse_datetime(self.config.get("end_date")) or now
        return start.date(), min(end, now).date()

    @override
    def get_records(self, context: Context | None) -> t.Iterable[dict[str, t.Any]]:
        self._current_context = context
        start, end = self.window_dates(context)
        for first, last in date_windows(start, end):
            self._window = (first.isoformat(), last.isoformat())
            self.logger.info("whatconverts_leads: account %s, %s to %s", (context or {}).get("account_id"), first, last)
            yield from RESTStream.get_records(self, context)

    @override
    def get_url_params(self, context: Context | None, next_page_token: t.Any | None) -> dict[str, t.Any]:
        params = super().get_url_params(context, next_page_token)
        first, last = self._window
        # Dates are UTC days, both inclusive.
        params.update({"start_date": first, "end_date": last, "order": "asc"})
        return params

    @override
    def post_process(self, row: dict, context: Context | None = None) -> dict | None:
        row = super().post_process(row, context) or {}
        for name in JSON_FIELDS:
            row[name] = json_text(row.get(name))
        for name in NUMBER_FIELDS:
            row[name] = number(row.get(name))
        for name in TEXT_FIELDS:
            value = row.get(name)
            if value is not None and not isinstance(value, str):
                row[name] = json_text(value) if isinstance(value, (dict, list)) else str(value)
        return row


class PhoneNumbersStream(WhatConvertsStream):
    """Each account's tracking phone numbers."""

    name = "whatconverts_tracking_phone_numbers"
    path = "/tracking/numbers"
    primary_keys = ("phone_number_id",)
    records_jsonpath = "$.numbers[*]"
    per_page_param = "numbers_per_page"
    parent_stream_type = AccountsStream

    schema = th.PropertiesList(
        th.Property("phone_number_id", th.IntegerType, description="The tracking number's id"),
        ACCOUNT_ID,
        th.Property("profile_id", th.IntegerType, description="The profile's id"),
        th.Property("profile", th.StringType, description="The profile's name"),
        th.Property("phone_name", th.StringType, description="The number's name"),
        th.Property("tracking_number", th.StringType, description="The tracking number (E.164)"),
        th.Property("tracking_number_iso_country", th.StringType, description="The tracking number's country"),
        th.Property("destination_number", th.StringType, description="Where its calls ring (E.164)"),
        th.Property("destination_number_iso_country", th.StringType, description="The destination's country"),
        th.Property("swap_number", th.StringType, description="The number on the site it replaces"),
        th.Property("call_flow", th.StringType, description="The call flow"),
        th.Property("trigger", th.StringType, description="What shows the number (pool, source, ...)"),
        th.Property("source", th.StringType, description="The traffic source it tracks"),
        th.Property("medium", th.StringType, description="The traffic medium it tracks"),
        th.Property("campaign", th.StringType, description="The campaign it tracks"),
        th.Property("content", th.StringType, description="The content it tracks"),
        th.Property("keyword", th.StringType, description="The keyword it tracks"),
        th.Property("last_used", th.DateTimeType, description="When it last took a call"),
        th.Property("call_recording", th.BooleanType, description="Calls are recorded"),
        th.Property("voice", th.BooleanType, description="Takes calls"),
        th.Property("messaging", th.BooleanType, description="Takes text messages"),
        th.Property("pending_activation", th.BooleanType, description="Not active yet"),
    ).to_dict()

    @override
    def post_process(self, row: dict, context: Context | None = None) -> dict | None:
        row = super().post_process(row, context) or {}
        for name in ("tracking_number", "destination_number", "swap_number"):
            if row.get(name) is not None:
                row[name] = str(row[name])
        return row


class WebFormsStream(WhatConvertsStream):
    """Each account's tracked web forms."""

    name = "whatconverts_tracking_web_forms"
    path = "/tracking/forms"
    primary_keys = ("form_id",)
    records_jsonpath = "$.forms[*]"
    per_page_param = "forms_per_page"
    parent_stream_type = AccountsStream

    schema = th.PropertiesList(
        th.Property("form_id", th.IntegerType, description="The form's id"),
        ACCOUNT_ID,
        th.Property("profile_id", th.IntegerType, description="The profile's id"),
        th.Property("profile", th.StringType, description="The profile's name"),
        th.Property("form_name", th.StringType, description="The form's name"),
        th.Property("attribute_type", th.StringType, description="How the form is found (ID, Class, ...)"),
        th.Property("attribute_type_value", th.StringType, description="The form's id or class"),
        th.Property("submit_attribute_type", th.StringType, description="How the submit button is found"),
        th.Property("submit_attribute_type_value", th.StringType, description="The submit button's id or class"),
    ).to_dict()
