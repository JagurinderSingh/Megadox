# Megadox — NSE & Nifty Indices Market Data Pipeline

A collection of Python scripts that scrape, clean, and ingest Indian equity market data — index OHLC prices, valuation ratios (PE/PB/Div Yield), market breadth (advance/decline), and India VIX — from **NSE India** and **NiftyIndices** into a **CockroachDB** (Postgres-compatible) database. The project also documents how the undocumented NSE/NiftyIndices endpoints were reverse-engineered.

> ⚠️ **Disclaimer**: This project interacts with public-facing but undocumented/unofficial NSE India and NiftyIndices web endpoints (the same ones their own website frontends call). It is intended for personal research, learning, and analytics purposes only. It is not affiliated with, endorsed by, or supported by NSE or NiftyIndices. Endpoints, payload formats, and rate limits can change or break at any time without notice. Review and respect the [NSE Terms of Use](https://www.nseindia.com) and [NiftyIndices Terms of Use](https://www.niftyindices.com) before using this in any production or commercial context.

---

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Data Sources](#data-sources)
- [Project Structure](#project-structure)
- [Database Schema (expected tables)](#database-schema-expected-tables)
- [Setup](#setup)
- [Environment Variables](#environment-variables)
- [Usage](#usage)
- [CI/CD (GitHub Actions)](#cicd-github-actions)
- [How the Scraping Works](#how-the-scraping-works)
- [Reverse-Engineering Notes](#reverse-engineering-notes)
- [Logging & Email Reports](#logging--email-reports)
- [Known Quirks & Gotchas](#known-quirks--gotchas)
- [Roadmap Ideas](#roadmap-ideas)
- [License](#license)

---

## Overview

This pipeline pulls four categories of market data for NSE indices (NIFTY 50, sectoral indices, strategy indices, thematic indices, fixed-income indices, etc.):

| Data Type | Description | Target Table |
|---|---|---|
| **Price (OHLC)** | Daily open/high/low/close, shares traded, turnover | `price_metadata` |
| **Valuation** | PE ratio, PB ratio, dividend yield | `valuation_metadata` |
| **Market Breadth** | Market-wide advances/declines and ratio | `advance_decline_metadata` |
| **India VIX** | Volatility index OHLC, previous close, points/percentage change | `india_vix_metadata` |

Each data type has a **daily fetcher** (pulls today's IST market date via `megadox.core.dates.today_ist()`, scheduled Mon–Fri) and a **historical ingestion** script (interactively backfills a custom date range in rolling 30-day windows, with automatic fallback between two data sources for price and valuation).

---

## Architecture

```
                         ┌─────────────────────────┐
                         │   index_metadata table   │  (index_id, index_long_name,
                         │      (CockroachDB)       │   trading_index_name, source...)
                         └────────────┬────────────┘
                                      │ lookup name for index_id
                                      ▼
        ┌──────────────────────────────────────────────────────┐
        │                    Fetcher Scripts                    │
        │  ┌────────────┐  ┌────────────┐  ┌──────────────────┐ │
        │  │ NSE India  │  │  Nifty     │  │  Random UA +      │ │
        │  │ REST API   │  │  Indices   │  │  curl_cffi        │ │
        │  │ (GET)      │  │  (POST)    │  │  browser          │ │
        │  │            │  │            │  │  impersonation    │ │
        │  └─────┬──────┘  └─────┬──────┘  └──────────────────┘ │
        └────────┼───────────────┼───────────────────────────────┘
                 │               │
                 ▼               ▼
        ┌───────────────────────────────────┐
        │     Clean → Decimal-cast → Null    │
        │        normalize → De-dupe         │
        └────────────────┬────────────────────┘
                          ▼
        ┌───────────────────────────────────┐
        │   price_metadata / valuation_/     │
        │   advance_decline_/ india_vix_     │
        │           (CockroachDB)            │
        └────────────────┬────────────────────┘
                          ▼
                 ┌──────────────────┐
                 │ send_log_email.py│  → emails the day's
                 │  (SMTP over SSL) │    execution log as an
                 └──────────────────┘    attachment
```

**Key design choices:**
- **Two interchangeable data sources** (NSE India + NiftyIndices) for price/valuation history — if one source is missing data for a stale index, the other can be used as a fallback for that same date range.
- **Insert-or-update merge logic** — *implemented only in `src/megadox/ingestion/price.py` and `src/megadox/ingestion/valuation.py`*: before writing a row, the script `SELECT`s the existing row, counts how many non-null fields it has vs. the incoming API record, and only overwrites if the incoming record is *at least as complete*. This avoids a "richer" existing row being clobbered by a sparser one. `src/megadox/ingestion/india_vix.py` and `src/megadox/ingestion/advance_decline.py` do a plain `INSERT` with no such check — see [Known Quirks](#known-quirks--gotchas).
- **Trading-calendar reconciliation**: `pandas_market_calendars` (NSE `XNSE`, BSE `XBOM`) is used to compute the expected set of trading days for a date range, then diffed against what was actually ingested, to flag gaps. This runs in the two price/valuation historical-ingestion scripts.
- **Randomized User-Agent + `curl_cffi` impersonation** on every session to reduce the chance of being blocked/rate-limited by NSE's anti-bot layer, plus a random 1–10s sleep between requests.

---

## Data Sources

### 1. NSE India (`nseindia.com`)
Official exchange REST API (not publicly documented, but used by the NSE website itself).

| Purpose | Endpoint |
|---|---|
| Historical index OHLC | `GET /api/historicalOR/indicesHistory?indexType=<name>&from=<dd-mm-yyyy>&to=<dd-mm-yyyy>` |
| Historical index valuation (PE/PB/Div Yield) | `GET /api/historicalOR/indicesYield?indexType=<name>&from=<dd-mm-yyyy>&to=<dd-mm-yyyy>` |
| India VIX history | `GET /api/historicalOR/vixhistory?from=<dd-mm-yyyy>&to=<dd-mm-yyyy>` |
| Market-wide advance/decline (live) | `GET /api/live-analysis-advance` |
| Market-wide advance/decline (monthly historical) | `GET /api/historicalOR/advances-decline-monthly?year=<MON-YYYY>` |

A session must first `GET https://www.nseindia.com/` to acquire cookies before any API call will succeed — NSE rejects "cold" requests with no prior cookie handshake.

### 2. NiftyIndices (`niftyindices.com`)
The IISL/NSE Indices' own reporting backend, called via `Backpage.aspx` ASMX-style JSON endpoints.

| Purpose | Endpoint |
|---|---|
| Historical OHLC | `POST /Backpage.aspx/getHistoricaldatatabletoString` |
| Historical PE/PB/Div Yield | `POST /Backpage.aspx/getpepbHistoricaldataDBtoString` |
| Index dropdown list (name mapping) | `POST /Backpage.aspx/gethistoricaltypeindexdata` |

Payload shape (double-JSON-encoded, matching exactly what the site's own frontend sends):

```json
{
  "cinfo": "{'name':'NIFTY 50','startDate':'25-Mar-2026','endDate':'25-Mar-2026','indexName':'NIFTY 50'}"
}
```

See [`docs/Reverse_Engineering_API.pdf`](./docs/Reverse_Engineering_API.pdf) and [`docs/Payload_Analysis.pdf`](./docs/Payload_Analysis.pdf) for the full network-tab walkthrough of how these payloads and headers were discovered, including the exact `name` vs. `indexName` field mismatches between the two sites' index catalogs.

---

## Project Structure

```
.
├── .github/
│   └── workflows/
│       ├── price_valuation_india_vix.yml   # Daily: price + valuation + India VIX fetchers (Mon–Fri, 18:00 IST)
│       ├── advance_decline.yml             # Daily: advance/decline fetcher (Mon–Fri, 18:00 IST)
│       └── ci.yml                          # Push/PR: compileall + unit tests
├── docs/
│   ├── Reverse_Engineering_API.pdf         # Write-up: reverse-engineering the NiftyIndices private API
│   ├── Payload_Analysis.pdf                # Write-up: NSE India vs NiftyIndices payload/header analysis
│   └── sample_emails/                      # Example daily log-report emails from the GCP-VM-cron era
├── src/
│   └── megadox/
│       ├── core/                           # Shared db, http, dates (IST), and logging helpers
│       ├── fetchers/                       # Daily scheduled fetchers (advance_decline, price, valuation, india_vix)
│       ├── ingestion/                      # Interactive historical backfill scripts
│       └── notifications/
│           └── send_log_email.py           # Emails today's IST markdown execution log as an attachment
├── tests/
│   └── test_core.py                        # Unit & contract tests (dates, http, db URL, email, workflows)
├── logs/                                   # Runtime logs (gitignored)
├── .env.example                            # Template of supported environment variables
├── .gitignore                              # Excludes .env*, venv/, __pycache__/, logs/, etc.
├── pyproject.toml                          # Package metadata (src/ layout)
├── requirements.txt                        # Pinned runtime dependencies (UTF-8)
└── README.md
```

### Script categories at a glance

| Module | Cadence | Data Source(s) | Table |
|---|---|---|---|
| `megadox.fetchers.price` | Daily (cron, Mon–Fri) | NSE India | `price_metadata` |
| `megadox.ingestion.price` | On-demand / backfill | NSE India **or** NiftyIndices (user choice) | `price_metadata` |
| `megadox.fetchers.valuation` | Daily (cron, Mon–Fri) | NSE India | `valuation_metadata` |
| `megadox.ingestion.valuation` | On-demand / backfill | NSE India **or** NiftyIndices (user choice) | `valuation_metadata` |
| `megadox.fetchers.advance_decline` | Daily (cron, Mon–Fri) | NSE India | `advance_decline_metadata` |
| `megadox.ingestion.advance_decline` | On-demand / backfill | NSE India | `advance_decline_metadata` |
| `megadox.fetchers.india_vix` | Daily (cron, Mon–Fri) | NSE India | `india_vix_metadata` |
| `megadox.ingestion.india_vix` | On-demand / backfill | NSE India | `india_vix_metadata` |
| `megadox.notifications.send_log_email` | On-demand / optional post-run | — | (emails a log file) |

---

## Database Schema (expected tables)

The scripts assume these tables already exist in CockroachDB (they do **not** create tables).

### Current table snapshot

Output of `SHOW TABLES;` against the live cluster:

| # | Schema | Table | Type | Owner | Est. Row Count | Locality |
|---|---|---|---|---|---|---|
| 1 | public | `advance_decline_metadata` | table | postgres | 23 | REGIONAL BY TABLE IN PRIMARY REGION |
| 2 | public | `index_metadata` | table | postgres | 137 | REGIONAL BY TABLE IN PRIMARY REGION |
| 3 | public | `india_vix_metadata` | table | postgres | 29 | REGIONAL BY TABLE IN PRIMARY REGION |
| 4 | public | `price_data_source_metadata` | table | postgres | 0 | REGIONAL BY TABLE IN PRIMARY REGION |
| 5 | public | `price_metadata` | table | postgres | 4,932 | REGIONAL BY TABLE IN PRIMARY REGION |
| 6 | public | `valuation_data_source_metadata` | table | postgres | 0 | REGIONAL BY TABLE IN PRIMARY REGION |
| 7 | public | `valuation_metadata` | table | postgres | 4,476 | REGIONAL BY TABLE IN PRIMARY REGION |

> **Note:** `price_data_source_metadata` and `valuation_data_source_metadata` exist in the live schema but currently hold **0 rows** and are **not referenced by any script** in this repo. They appear to be reserved for tracking *which* upstream source (NSE India vs. NiftyIndices) supplied each price/valuation row — useful given the dual-source fallback design described in [Architecture](#architecture) — but nothing in the codebase writes to them yet. Populating them (or dropping them if they're stale scaffolding) is a good candidate for the [Roadmap](#roadmap-ideas).
>
> All seven tables use CockroachDB's `REGIONAL BY TABLE IN PRIMARY REGION` locality, i.e. single-region placement pinned to the cluster's primary region rather than multi-region survivability — consistent with this being a personal-scale analytics project rather than a globally-distributed service.

Below is the schema inferred from the `INSERT`/`UPDATE` queries in the code for the five tables the scripts actively use — adjust as needed for your own setup:

```sql
CREATE TABLE index_metadata (
    index_id            INT PRIMARY KEY,
    index_long_name     TEXT NOT NULL,      -- canonical name used by NSE India API
    trading_index_name  TEXT NOT NULL,      -- name used by NiftyIndices API
    source              TEXT,               -- last source used to update this index
    last_updated_time   TIMESTAMP,
    data_origin_date    DATE                -- earliest date successfully backfilled
);

CREATE TABLE price_metadata (
    index_id            INT REFERENCES index_metadata(index_id),
    trade_date          DATE,
    open_price          DECIMAL,
    high_price          DECIMAL,
    low_price           DECIMAL,
    close_price         DECIMAL,
    shares_traded       DECIMAL,
    turnover_inr_cr      DECIMAL,
    last_updated_time   TIMESTAMP,
    PRIMARY KEY (index_id, trade_date)
);

CREATE TABLE valuation_metadata (
    index_id            INT REFERENCES index_metadata(index_id),
    trade_date          DATE,
    pe_ratio            DECIMAL,
    pb_ratio            DECIMAL,
    div_yield           DECIMAL,
    last_updated_time   TIMESTAMP,
    PRIMARY KEY (index_id, trade_date)
);

CREATE TABLE advance_decline_metadata (
    trade_date              DATE PRIMARY KEY,
    advances                DECIMAL,
    declines                DECIMAL,
    advance_decline_ratio   DECIMAL,
    last_updated_time       TIMESTAMP
);

CREATE TABLE india_vix_metadata (
    index_id                INT,
    trade_date               DATE,
    open_price               DECIMAL,
    high_price                DECIMAL,
    low_price                 DECIMAL,
    close_price               DECIMAL,
    previous_close_price     DECIMAL,
    points_change            DECIMAL,
    percentage_change        DECIMAL,
    last_updated_time        TIMESTAMP,
    PRIMARY KEY (index_id, trade_date)
);
```

> `index_metadata` needs to be seeded with the `Trading_Index_Name` (NiftyIndices) ↔ `Index_long_name` (NSE India) mapping for every index you track before the fetchers can look up an `index_id`. The current scripts define this mapping inline (see each script's hard-coded `index_dictionary`) rather than in a single shared reference file — see the [Roadmap](#roadmap-ideas) item about consolidating it.

> ℹ️ **`src/megadox/core/db.py` now provides a centralized connection builder** (`get_database_url()` / `get_engine()`) with URL-encoded credentials and full env-var overrides (`DB_URL`, `DB_USER`, `DB_HOST`, `DB_PORT`, `DB_NAME`). The individual legacy fetcher/ingestion scripts still carry their own inline `database_engine_connection()` functions until migrated to call `core.db.get_engine()`.

---

## Setup

> These instructions are for deploying this exact codebase for its own use case; see [License](#license) before reusing any part of it elsewhere.

### 1. Clone & install dependencies

```bash
git clone <this-repo-url>
cd <this-repo>
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
pip install --no-deps -e .
```

### 2. Provision a database

Any Postgres-wire-compatible database works; the scripts were built against **CockroachDB Cloud** (`sslmode=verify-full`). Create the tables from the [schema above](#database-schema-expected-tables), then seed `index_metadata` using the `index_dictionary` mapping defined in the fetcher scripts (see the note in [Database Schema](#database-schema-expected-tables)).

### 3. Configure environment variables

Copy `.env.example` to `.env` in the project root and fill in your credentials (see [below](#environment-variables)).

### 4. Verify & run a script

```bash
python -m unittest discover -s tests -v
python -m megadox.fetchers.price
```

---

## Environment Variables

Create a `.env` file from `.env.example` (never commit `.env` — it is ignored by `.gitignore`):

```dotenv
# CockroachDB / Postgres connection
database_password_cockroach_db=your_cockroachdb_password

# Optional overrides used by src/megadox/core/db.py
# DB_URL=cockroachdb://postgres:password@host:26257/index_value_strategy?sslmode=verify-full
# DB_USER=postgres
# DB_HOST=megadox-27437.j77.aws-ap-south-1.cockroachlabs.cloud
# DB_PORT=26257
# DB_NAME=index_value_strategy

# Email reporting (megadox.notifications.send_log_email) — Gmail SMTP over SSL
sender_email=you@gmail.com
receiver_email=you@gmail.com
email_app_password=your_gmail_app_password

# Optional override for log directory (defaults to <project_root>/logs)
# LOG_DIR=/path/to/logs
```

> `email_app_password` must be a Gmail **App Password**, not your regular account password (Gmail requires 2FA + App Passwords for SMTP access from scripts).

---

## Usage

### Daily fetchers (designed for cron / CI)

Each daily fetcher fetches today's IST market date (`megadox.core.dates.today_ist()`) and exits cleanly on Saturday/Sunday (`is_weekend()`), then cleans and inserts the data for every index in its `index_dictionary`.

```bash
python -m megadox.fetchers.price
python -m megadox.fetchers.valuation
python -m megadox.fetchers.advance_decline
python -m megadox.fetchers.india_vix
python -m megadox.notifications.send_log_email   # optional: emails today's IST log file as an attachment
```

**Historical GCP VM crontab** (IST) — this is what actually ran the pipeline for the project's first ~3 months, before it moved to [GitHub Actions](#cicd-github-actions). Reconstructed from real execution logs, not illustrative:

```cron
30 16 * * *  cd /home/<user>/Megadox && git pull                                                        >> logs/fetch_log_$(date +\%d-\%m-\%Y).md 2>&1
45 16 * * *  cd /home/<user>/Megadox && /home/<user>/Megadox/venv/bin/python daily_fetcher_price.py      >> logs/fetch_log_$(date +\%d-\%m-\%Y).md 2>&1
15 17 * * *  cd /home/<user>/Megadox && /home/<user>/Megadox/venv/bin/python valuation_daily_fetcher.py  >> logs/fetch_log_$(date +\%d-\%m-\%Y).md 2>&1
45 17 * * *  cd /home/<user>/Megadox && /home/<user>/Megadox/venv/bin/python india_vix_daily.py          >> logs/fetch_log_$(date +\%d-\%m-\%Y).md 2>&1
0  18 * * *  cd /home/<user>/Megadox && /home/<user>/Megadox/venv/bin/python adv_dec_daily_fetcher.py    >> logs/fetch_log_$(date +\%d-\%m-\%Y).md 2>&1
```

Note the 30-minute spacing between steps (not 5 minutes) and the `git pull` step before every run, plus that the schedule itself has no day-of-week filter — same gap as the current GitHub Actions workflows (see [CI/CD](#cicd-github-actions)). `logs_email.py` isn't in this crontab either; the emailed log report was a separate, apparently manually-added step (see [Logging & Email Reports](#logging--email-reports)).

### Interactive historical backfills

These scripts prompt for input on the command line — run them manually, not via cron.

```bash
python -m megadox.ingestion.price
```
```
Enter Index ID: 3
Enter Data Source Preference (NSE INDIA/NIFTY INDICES): NSE INDIA
Enter 1 to Proceed and 0 to Abort: 1
Enter Starting Day: 1
Enter Starting Month: 1
Enter Starting Year: 2020
Enter Ending Day: 31
Enter Ending Month: 12
Enter Ending Year: 2024
```

The script then walks the date range in rolling 30-day windows (NSE India's historical endpoints reject windows wider than ~1 year, and NiftyIndices' response quality degrades noticeably beyond ~3–4 months per the notes in `Payload_Analysis.pdf`), sleeping a random 1–10 seconds between requests, and reconciles the ingested dates against the official NSE/BSE trading calendars at the end.

Same day/month-range pattern applies to:

```bash
python -m megadox.ingestion.valuation
python -m megadox.ingestion.india_vix
```

`python -m megadox.ingestion.advance_decline` prompts for a **month range** instead of exact days, and pulls exclusively from NSE India's monthly advance/decline endpoint (no NiftyIndices option, no data-source prompt):

```
Enter Starting Month (First Three Letters of Month): JAN
Enter Starting Year: 2023
Enter Ending Month (First Three Letters of Month): DEC
Enter Ending Year: 2024
```

---

## CI/CD (GitHub Actions)

Three workflows in `.github/workflows/` run the daily fetchers and CI checks on GitHub-hosted runners:

| Workflow file | Name | Modules run (in order) |
|---|---|---|
| `price_valuation_india_vix.yml` | Daily Price, Valuation and India Vix Database Updater | `megadox.fetchers.price` → `megadox.fetchers.valuation` → `megadox.fetchers.india_vix` |
| `advance_decline.yml` | Daily Advance Decline Database Updater | `megadox.fetchers.advance_decline` |
| `ci.yml` | CI | `compileall` + `python -m unittest discover -s tests -v` on push/PR to `main` |

**Trigger:** both updater workflows run on `schedule: cron: '30 12 * * 1-5'` (12:30 UTC = **18:00 IST**, Monday–Friday) plus `workflow_dispatch` for manual runs, with `concurrency:` blocks preventing overlapping runs. All four fetchers also guard against weekends internally via `megadox.core.dates.is_weekend(today_ist())`.

**Runner setup:** `ubuntu-latest`, Python 3.13 (`actions/setup-python@v5`), dependencies installed via `pip install -r requirements.txt` followed by `pip install --no-deps -e .`, each script run with `PYTHONUNBUFFERED=1`.

**Secrets required:** `DATABASE_PASSWORD_COCKROACH_DB`, injected as the `database_password_cockroach_db` environment variable for every fetcher step. Set this under **Settings → Secrets and variables → Actions** in the GitHub repo.

**Gaps to be aware of:**
- Neither updater workflow invokes `megadox.notifications.send_log_email` yet — see [Logging & Email Reports](#logging--email-reports) for what's needed to enable it.
- The historical-ingestion scripts (`megadox.ingestion.*`) are interactive and not wired into any workflow.
- Because both workflows schedule for the exact same time (12:30 UTC) and hit the same CockroachDB instance, watch for connection-pool contention if your plan has a low concurrent-connection limit.
- GitHub-hosted runners share well-known IP ranges; if NSE's anti-bot layer starts throttling Actions runs more than a local/VPS cron job, that's a likely cause.

---

## How the Scraping Works

1. **Session bootstrap** — every fetch first does a plain `GET` to the site's homepage to collect anti-bot cookies before hitting the real API.
2. **Browser impersonation** — requests are sent via [`curl_cffi`](https://github.com/lexiforest/curl_cffi) with `impersonate="chrome1XX"`, matched to a randomly chosen realistic Chrome User-Agent string, so TLS/HTTP2 fingerprints look like a real browser rather than `python-requests`.
3. **Randomized pacing** — a `random.uniform(1, 10)` (or `2, 5` for the cookie-priming step) second sleep is inserted between requests to avoid bursty, obviously-automated traffic patterns.
4. **Cleaning pipeline** (`data_inject_*_database` functions):
   - Strip whitespace from all string fields.
   - Normalize a wide set of "empty" sentinel values (`"None"`, `"0"`, `"-"`, `"NaN"`, `"null"`, etc.) to `None`.
   - Cast numeric-looking values to `Decimal`; fall back to `str` if casting fails.
   - Parse source-specific date formats (`%d-%b-%Y`, `%d %b %Y`) into a single `date` object.
5. **Merge-safe upsert** *(price + valuation historical ingestion only)* — the script first `SELECT`s any existing row for that `(index_id, trade_date)`, counts how many of its fields are non-null, and compares that to how many fields the incoming API record has. It only performs an `INSERT`/`UPDATE` when the incoming row is at least as complete. `vix_historical_data_fetch.py` and `adv_dec_ingestion.py` skip this check and `INSERT` directly.
6. **Trading-calendar reconciliation** — after a price/valuation backfill, `pandas_market_calendars` computes the true set of NSE/BSE trading days in the requested range and diffs it against the set of dates actually written, surfacing any gaps or unexpected extra dates in the final summary.

**Failure handling is not uniform, and one mode is a real gap:**
- A non-200 HTTP response triggers a deliberate `sys.exit()` after logging the error code — this is intentional, if abrupt.
- A network-level failure (DNS, timeout, connection reset) is a **different story**: the `session.get(...)` call in every daily fetcher and the historical scripts is **not wrapped in `try`/`except`**, so `curl_cffi`'s exception propagates as an unhandled traceback and kills the script mid-loop — no partial results are logged for the indices after the one that failed. This is confirmed in production logs (see [Known Quirks](#known-quirks--gotchas)): two separate weekend runs both crashed identically on the very first index with a 10-second curl timeout.

---

## Reverse-Engineering Notes

The two PDFs in this repo document the process of finding and validating the private endpoints used above:

- **`Reverse_Engineering_API.pdf`** — step-by-step browser DevTools walkthrough of the NiftyIndices "Historical Data Reports" page, showing how each dropdown selection fires an XHR request, culminating in the `getHistoricaldatatabletoString` POST call and its full `cinfo` payload/response shape, plus the full index dropdown catalog returned by `gethistoricaltypeindexdata`.
- **`Payload_Analysis.pdf`** — a focused audit of payload validation quirks discovered by fuzzing the `cinfo.name` field (e.g., the backend does fuzzy/`LIKE`-style matching, ignores the `indexName` key entirely, requires the key to exist but tolerates an empty string, and crashes with what looks like a `KeyError` if the key is missing outright). This is why `index_metadata.trading_index_name` sometimes differs slightly from the "official" display name — a small suffix like " INDEX" was appended where needed to make the fuzzy match succeed for indices whose canonical long-form name is under-specified.

These notes exist purely to explain *why* the payload-construction code in `data_ingestion_price.py` / `valuation_data_ingestion.py` looks the way it does — they're not step-by-step instructions for bypassing any access controls, since none were found (these are unauthenticated, publicly reachable endpoints already used by the sites' own frontends).

---

## Logging & Email Reports

- All fetch/ingestion scripts use Python's `logging` module with a boxed, human-readable console format (`╔══╗` banners, `┌──┐` sections) rather than default log lines, so logs read cleanly when redirected to a file.
- `src/megadox/notifications/send_log_email.py` resolves `<project_root>/logs/fetch_log_<dd-mm-yyyy>.md` using today's IST date (overridable via `LOG_DIR`), validates required email env vars (`sender_email`, `receiver_email`, `email_app_password`), and emails the log as an attachment via Gmail SMTP over SSL (port 465). If the file isn't found, it still sends the email without an attachment; missing credentials or SMTP/SSL errors return exit code `1`.

### History: GCP VM → GitHub Actions migration broke the email step

For roughly the first three months of this project, the daily scripts ran on a **Google Cloud Platform VM instance** via a real crontab (the same pattern shown in [Usage](#usage)), with `logs_email.py` running routinely as the last step — the `docs/sample_emails/` folder holds examples of what those daily reports looked like.

When execution moved to **GitHub Actions**, the email step was **not** carried over into either workflow (see [CI/CD](#cicd-github-actions)), so the routine email report has been off since the migration.

**To restore it on GitHub Actions:**
1. Add three repo secrets under **Settings → Secrets and variables → Actions**: `SENDER_EMAIL`, `RECEIVER_EMAIL`, and `EMAIL_APP_PASSWORD`.
2. Add a final `if: always()` step to both `price_valuation_india_vix.yml` and `advance_decline.yml` that runs `python -u -m megadox.notifications.send_log_email` with those secrets mapped to `sender_email`, `receiver_email`, and `email_app_password`.
3. Make sure the fetcher steps in the same job tee/append output to `logs/fetch_log_$(date +\%d-\%m-\%Y).md` before the email step runs (the script already resolves `<project_root>/logs/` cleanly on both Linux and Windows).

---

## Known Quirks & Gotchas

- **NSE India historical endpoints** silently return `200 OK` with empty/partial data for windows that are too wide — keep backfill windows to ~30 days at a time (already handled by the rolling-window logic).
- **NiftyIndices' `getHistoricaldatatabletoString`** silently truncates full-year date ranges to ~3–4 months of actual data even when the request looks successful — see the note at the top of `Payload_Analysis.pdf`. Prefer NSE India for long backfills and use NiftyIndices mainly as a fallback for indices/date-ranges where NSE India has gaps.
- **Weekend guard & IST dates**: All four daily fetchers (`megadox.fetchers.*`) now check `megadox.core.dates.is_weekend(today_ist())` and use IST dates instead of runner UTC dates, and both updater workflows run Mon–Fri only (`cron: '30 12 * * 1-5'`).
- **Merge-safe upsert isn't universal**: `src/megadox/ingestion/price.py` and `src/megadox/ingestion/valuation.py` check the existing row's completeness before writing; `src/megadox/ingestion/india_vix.py` and `src/megadox/ingestion/advance_decline.py` do a plain `INSERT` with no `ON CONFLICT` clause.
- **Legacy DB connection helpers**: `src/megadox/core/db.py` centralizes URL construction with `DB_URL`/`DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER` overrides and URL-encoded credentials, though the legacy fetcher/ingestion scripts have not yet all been migrated to call it.
- **Lean `requirements.txt`**: Trimmed to the 7 direct runtime dependencies in clean UTF-8 (no BOM) and kept in sync with `pyproject.toml`.
- **Never commit `.env`** — `.gitignore` excludes `.env*` (except `.env.example`), `venv/`, `__pycache__/`, and runtime `logs/`.
- **CockroachDB egress limits**: a recent commit ("Minor Improvements and DB Relocate due to Egress Limits") indicates the original CockroachDB Cloud instance hit its free-tier egress cap and the project's data source was relocated as a result. Because the connection details are hardcoded per-script (see above), that migration meant editing every file individually rather than one config value.

---

## Roadmap Ideas

- [x] ~~Add a `.gitignore`~~ — present and updated for `.env*`, `logs/*.md`, `logs/*.log`, build/cache artifacts
- [x] ~~Document the GitHub Actions workflow(s)~~ — see [CI/CD](#cicd-github-actions)
- [x] ~~Fix the weekend guard & IST dates~~ — added `is_weekend(today_ist())` to all 4 fetchers and updated cron to Mon–Fri (`30 12 * * 1-5`)
- [x] ~~Clean up `requirements.txt` & add `pyproject.toml`~~ — trimmed to 7 direct packages in UTF-8 (no BOM) and synced with `pyproject.toml`
- [x] ~~Add automated unit & contract tests~~ — `tests/test_core.py` + `.github/workflows/ci.yml`
- [x] ~~Add shared DB URL builder & relative log path~~ — `src/megadox/core/db.py` and `send_log_email.py` (with `LOG_DIR` override and strict validation)
- [ ] Migrate legacy fetcher/ingestion scripts to call `megadox.core.db.get_engine()` and `megadox.core.http` directly
- [ ] Wrap the `session.get(...)` network calls in `try`/`except` with retry/backoff for transient timeouts, so one slow response doesn't crash the entire index loop
- [ ] Extend the merge-safe upsert check (or `ON CONFLICT DO NOTHING`) to `src/megadox/ingestion/india_vix.py` and `src/megadox/ingestion/advance_decline.py`
- [ ] Wire `megadox.notifications.send_log_email` as an `if: always()` step in the updater workflows once `SENDER_EMAIL`/`RECEIVER_EMAIL`/`EMAIL_APP_PASSWORD` are added to GitHub Secrets
- [ ] Move the hard-coded `index_dictionary` into a single shared module or DB-driven lookup
- [ ] Document the current database provider/plan in [Setup](#setup) now that the project has moved once already due to egress limits, so the next migration is a config change, not a rewrite
- [ ] Decide the fate of `price_data_source_metadata` and `valuation_data_source_metadata` — both exist in the live schema with 0 rows and no script writes to them; either wire them up to record which upstream source (NSE India vs. NiftyIndices) supplied each row, or drop them to avoid schema drift (see [Database Schema](#database-schema-expected-tables))
- [ ] Containerize (`Dockerfile` + `docker-compose.yml`) for easier deployment alongside the existing GitHub Actions workflow

---

## License

**Proprietary — All Rights Reserved. No reuse, copying, modification, or redistribution permitted.**

This repository is public **for viewing purposes only**. No license is granted, express or implied, to use, copy, modify, merge, publish, distribute, sublicense, or sell copies of this code, in whole or in part, for any purpose, commercial or non-commercial, without prior written permission from the copyright holder.
>
> ```
> Copyright (c) 2026 Megadox. All Rights Reserved.
>
> This source code and associated documentation files are proprietary
> and confidential. Unauthorized copying, modification, distribution,
> or use of this software, via any medium, is strictly prohibited
> without the express prior written permission of the copyright holder.
> ```

This repository was archived on 7 September 2026 at 00:15 IST.
