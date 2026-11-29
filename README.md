# tap-whatconverts

`tap-whatconverts` is a Singer tap for WhatConverts.

Built with the [Meltano Tap SDK](https://sdk.meltano.com) for Singer Taps.

<!--

Developer TODO: Update the below as needed to correctly describe the install procedure. For instance, if you do not have a PyPi repo, or if you want users to directly install from your git repo, you can modify this step as appropriate.

## Installation

Install from PyPi:

```bash
pipx install tap-whatconverts
```

Install from GitHub:

```bash
pipx install git+https://github.com/ORG_NAME/tap-whatconverts.git@main
```

-->

## Aria branch (`aria`, tags `v*-aria.N`)

What Aria's runner installs (aria-singer-taps' `whatconverts` connector). `main` is what Hotglue installs, untouched.

- Auth: a WhatConverts **master (agency)** API token and secret (HTTP basic). It reaches every account of the agency; `account_ids` keeps only some.
- Streams: `whatconverts_accounts`, then per account `whatconverts_profiles`, `whatconverts_leads`, `whatconverts_tracking_phone_numbers`, `whatconverts_tracking_web_forms`. Every row carries `account_id` (text).
- Leads: by `date_created`, from `start_date` on the first sync, later from each account's bookmark less `lookback_days` (default 30), to `end_date` (default today, UTC), in windows of at most 365 days (WhatConverts refuses a range over 400 days), 2,500 leads a page.
- Free-form objects (`additional_fields`, `lead_analysis`, `mapped_fields`, `custom_fields`, ...) are JSON text; `quote_value`/`sales_value` are numbers.
- Every list endpoint is paged (`page_number`/`total_pages`). 429/5xx are retried with back-off; a failed request logs one `REQUEST FAILED` line (tap, stream, status, account, window, a short error phrase), never the token or secret.

`uv run --group test pytest tests` runs the tests against a mocked API.

## Configuration

### Accepted Config Options

<!--
Developer TODO: Provide a list of config options accepted by the tap.

This section can be created by copy-pasting the CLI output from:

```
tap-whatconverts --about --format=markdown
```
-->

A full list of supported settings and capabilities for this
tap is available by running:

```bash
tap-whatconverts --about
```

### Configure using environment variables

This Singer tap will automatically import any environment variables within the working directory's
`.env` if the `--config=ENV` is provided, such that config values will be considered if a matching
environment variable is set either in the terminal context or in the `.env` file.

### Source Authentication and Authorization

<!--
Developer TODO: If your tap requires special access on the source system, or any special authentication requirements, provide those here.
-->

## Usage

You can easily run `tap-whatconverts` by itself or in a pipeline using [Meltano](https://meltano.com/).

### Executing the Tap Directly

```bash
tap-whatconverts --version
tap-whatconverts --help
tap-whatconverts --config CONFIG --discover > ./catalog.json
```

## Developer Resources

Follow these instructions to contribute to this project.

### Initialize your Development Environment

```bash
pipx install poetry
poetry install
```

### Create and Run Tests

Create tests within the `tests` subfolder and
  then run:

```bash
poetry run pytest
```

You can also test the `tap-whatconverts` CLI interface directly using `poetry run`:

```bash
poetry run tap-whatconverts --help
```

### Testing with [Meltano](https://www.meltano.com)

_**Note:** This tap will work in any Singer environment and does not require Meltano.
Examples here are for convenience and to streamline end-to-end orchestration scenarios._

<!--
Developer TODO:
Your project comes with a custom `meltano.yml` project file already created. Open the `meltano.yml` and follow any "TODO" items listed in
the file.
-->

Next, install Meltano (if you haven't already) and any needed plugins:

```bash
# Install meltano
pipx install meltano
# Initialize meltano within this directory
cd tap-whatconverts
meltano install
```

Now you can test and orchestrate using Meltano:

```bash
# Test invocation:
meltano invoke tap-whatconverts --version
# OR run a test `elt` pipeline:
meltano run tap-whatconverts target-jsonl
```

### SDK Dev Guide

See the [dev guide](https://sdk.meltano.com/en/latest/dev_guide.html) for more instructions on how to use the SDK to
develop your own taps and targets.
