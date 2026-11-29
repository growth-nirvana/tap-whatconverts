"""WhatConverts tap class."""

from __future__ import annotations

import sys

from singer_sdk import Tap
from singer_sdk import typing as th

from tap_whatconverts import streams

if sys.version_info >= (3, 12):
    from typing import override
else:
    from typing_extensions import override


class TapWhatConverts(Tap):
    """WhatConverts tap class."""

    name = "tap-whatconverts"

    config_jsonschema = th.PropertiesList(
        th.Property(
            "api_key",
            th.StringType(nullable=False),
            required=True,
            secret=True,
            title="API Token",
            description="A WhatConverts master (agency) API token: it reaches every account of the agency",
        ),
        th.Property(
            "secret_key",
            th.StringType(nullable=False),
            required=True,
            secret=True,
            title="API Secret",
            description="The API token's secret",
        ),
        th.Property(
            "start_date",
            th.DateTimeType(nullable=True),
            description="The first day of leads on the first sync (default: 30 days ago)",
        ),
        th.Property(
            "end_date",
            th.DateTimeType(nullable=True),
            description="The last day of leads (inclusive; default: today, UTC)",
        ),
        th.Property(
            "lookback_days",
            th.IntegerType(nullable=True),
            description="Days before each account's bookmark read again on every run (lead status, quote and sales values change after a lead). Default 30.",
        ),
        th.Property(
            "account_ids",
            th.ArrayType(th.StringType),
            description="Only these accounts (ids). Default: every account the token reaches.",
        ),
        th.Property(
            "user_agent",
            th.StringType(nullable=True),
            description="User-Agent header sent with each request",
        ),
    ).to_dict()

    @override
    def discover_streams(self) -> list[streams.WhatConvertsStream]:
        return [
            streams.AccountsStream(self),
            streams.ProfilesStream(self),
            streams.LeadsStream(self),
            streams.PhoneNumbersStream(self),
            streams.WebFormsStream(self),
        ]


if __name__ == "__main__":
    TapWhatConverts.cli()
