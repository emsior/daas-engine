# Case study: from a shop's sales export to a weekly report

A shop sends an order export as CSV (or XLSX). The engine detects the columns, runs the `ecommerce_demo` pipeline and returns a report in Markdown, JSON or HTML. This page follows one file through that flow in self-hosted mode. The data is a synthetic fixture shipped in the repository, with no client data.

## The input

[`data/fixtures/client_export_pl.csv`](../data/fixtures/client_export_pl.csv) has 15 orders. Header and first three rows:

```csv
Nr zamówienia;Data sprzedaży;Nazwa produktu;Kategoria;Ilość;Wartość brutto;Koszt zakupu;Rabat;Status zamówienia
2026/08/0001;01.08.2026;Fotel biurowy ERGO;Meble;1;899,00 zł;540,00 zł;0%;Zrealizowane
2026/08/0002;01.08.2026;Biurko regulowane 120;Meble;1;1 299,00 zł;870,00 zł;5%;Zrealizowane
2026/08/0003;02.08.2026;Lampka LED;Akcesoria;3;237,00 zł;120,00 zł;0%;Zrealizowane
```

What makes it awkward for a generic CSV reader:

- Polish column names.
- `;` as the separator.
- Amounts with a space as thousands separator, a decimal comma and a `zł` suffix.
- Dates as `dd.mm.yyyy`.
- A discount column in percent (`5%`).
- Order statuses in Polish.

## Step 1: the columns are detected, not configured

`POST /upload` returned this mapping:

| Engine field | Column in the file |
|---|---|
| `order_id` | Nr zamówienia |
| `date` | Data sprzedaży |
| `product` | Nazwa produktu |
| `category` | Kategoria |
| `quantity` | Ilość |
| `revenue` | Wartość brutto |
| `cost` | Koszt zakupu |
| `discount` | Rabat |
| `status` | Status zamówienia |

The response also reported `rows: 15`, `confidence: 1.0` and `ready: true`. `confidence` is the share of six core fields (`order_id`, `date`, `product`, `revenue`, `cost`, `status`) that the mapper found among the headers. It does not say that each match is correct. `ready` is true when at least one row is left after mapping. `unmapped_columns` was empty and `profit` was generated as revenue minus cost. The mapper in [`app/sources/csv_mapper.py`](../app/sources/csv_mapper.py) normalizes each header (lowercase, no diacritics, no spaces) and looks it up in an alias list for each engine field, first as an exact match, then as a partial match.

## Step 2: one call runs the pipeline

`POST /run` with the `run_payload` from the upload response returned:

- `run_status`: `SUCCESS`
- `data_status`: `LIVE_DATA`
- `records_processed`: `15`
- `narrative_source`: `TEMPLATE`
- `error`: `null`

The report of this run is then available from `GET /reports/run/{run_id}` with `fmt=md`, `fmt=json` or `fmt=html`, where `run_id` comes from the run response. `GET /reports/ecommerce_demo/latest` serves the last report written for the pipeline. The flow is described in the [README](../README.md).

## Step 3: what the report says

Three figures, as the report prints them:

| Label | In English | Value | Meaning |
|---|---|---|---|
| Przychód | Revenue | 7 255,95 | Sum of revenue of the completed and pending orders (13 of 15). |
| Marża | Margin | 30,26 % | Profit ÷ revenue of the same 13 orders. |
| Średni rabat | Average discount | 8,46 % | Mean of the per-order discount of the same 13 orders. |

The verdict line reads **MARŻA WSTĘPNA (W TYM OCZEKUJĄCE)**, "preliminary margin (incl. pending)", because one pending order is part of the result.

The section "Podstawa wniosków" (basis for conclusions) says what the file does not support. One of its lines:

> Do sprawdzenia: 2 zamówienia stratne z ustalonym kosztem, łącznie -66,35; z rabatem > 20%: 2 (-66,35). Współwystępowanie straty i rabatu nie dowodzi przyczyny — raport nie formułuje porady o rabatach.

It means: two loss-making orders with a known cost, -66,35 in total, are there to check, and both had a discount above 20%. A loss and a discount on the same order do not prove that the discount caused the loss, so the report gives no advice on discounts. The orders are `2026/08/0009` (discount 40 %, profit -50,60) and `2026/08/0013` (discount 25 %, profit -15,75).

The same section says that the week-over-week deltas have no basis here. The file has no `export_start` and `export_end` columns, so the range of the export is unconfirmed and its first and last weeks may be incomplete. The report still prints the deltas and marks them as having no basis. The texts are built in [`app/reporting/narrative.py`](../app/reporting/narrative.py).

Statuses are treated differently. The report counts 12 completed, 1 pending, 1 refunded and 1 cancelled order. The mapper reads `Wysłane` as completed, so the 12 are 11 `Zrealizowane` rows plus 1 `Wysłane` row. The pending order (`Oczekujące`) counts toward revenue, and the report shows its part separately: 199,00 of 7 255,95. The revenue of 7 255,95 equals the 15 rows minus the `Zwrot` row (349,00) and the `Anulowane` row (178,00). The rules are in [`app/transforms/ecommerce_transform.py`](../app/transforms/ecommerce_transform.py) and [`app/sources/csv_mapper.py`](../app/sources/csv_mapper.py).

## Two design decisions

**A. A missing live source falls back to a fixture and says so.** The fallback applies only to runs without an uploaded file. The engine then tries the configured sources in order: Apify (when its token and dataset id are set), then the file named in `ECOMMERCE_CSV_PATH`. When no source is configured, or no configured source succeeds, the pipeline does not fail. It runs on sample data and sets `data_status` to `MOCK_DATA`. The report header shows the label. An uploaded file is never replaced by sample data, unless the run request sets `force_mock: true`. If the uploaded file cannot be read or mapped during the run, the run ends with `run_status` `FAILED`, `data_status` `BLOCKED_MISSING_SECRET`, an `error` text and `null` report links. The runner sets this one status for every failed run, whatever the cause. A file with no row left after mapping (`ready: false` at upload) still runs: `run_status` is `PARTIAL`, `records_processed` is `0`, and a report is written. See [`app/sources/ecommerce_source.py`](../app/sources/ecommerce_source.py), [`app/pipelines/runner.py`](../app/pipelines/runner.py), [`app/core/config.py`](../app/core/config.py) and [`docs/DEPLOY.md`](DEPLOY.md). The alternative not taken is to fail with an error. The cost: a run can succeed on sample data, so a reader who skips the label may take demo numbers for real ones.

**B. Columns are detected by header aliases, not by per-client configuration.** It buys onboarding without a mapping step: a new export works if its headers are known (Polish and English aliases). Its limit is the input shape. The mapper targets the order-level e-commerce schema and needs a date column and a revenue column. Without either, the upload is rejected with HTTP 422. A missing order id column is not an error: the mapper generates `ROW-00001`, `ROW-00002` and so on. A header that no alias matches ends up in `unmapped_columns`. Partial matching can attach a similarly named column to the wrong field, so the mapping in the upload response is there to be checked before the run. See [`app/sources/csv_mapper.py`](../app/sources/csv_mapper.py) and [`docs/pilot/INPUT_REQUIREMENTS_PL.md`](pilot/INPUT_REQUIREMENTS_PL.md). The alternative not taken is a mapping file written per client.

## Limits

- The data is synthetic. No client data was used.
- Every number on this page comes from one small file: 15 orders over 14 days (01.08–14.08.2026). They fall into three ISO weeks, and the first, 2026-W31, holds only two of those days.
- The mapper supports one input schema: e-commerce orders, as CSV or XLSX.
- The report text is in Polish and generated from a template here (`narrative_source`: `TEMPLATE`). With `language` set to `en`, the title is in English and data tables show raw field names such as `margin_pct` as headers. Nothing else changes; see the [README](../README.md).
- This page makes no performance claims.

## Reproduce it

From a fresh clone, Python 3.12.3, run on 2026-12-22:

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock && pip install --no-deps -e .
export DAAS_API_KEY="$(openssl rand -hex 32)"
python -m app.main &
for i in $(seq 30); do curl -sf localhost:8000/health >/dev/null && break; sleep 1; done
UPLOAD=$(curl -fsS -H "X-API-Key: $DAAS_API_KEY" -F "file=@data/fixtures/client_export_pl.csv" -F "client_name=Demo Shop" localhost:8000/upload)
printf '%s\n' "$UPLOAD"
PAYLOAD=$(printf '%s' "$UPLOAD" | python -c 'import json, sys; print(json.dumps(json.load(sys.stdin)["run_payload"]))')
RUN=$(curl -fsS -X POST localhost:8000/run -H "X-API-Key: $DAAS_API_KEY" -H "Content-Type: application/json" -d "$PAYLOAD")
printf '%s\n' "$RUN"
RUN_ID=$(printf '%s' "$RUN" | python -c 'import json, sys; print(json.load(sys.stdin)["run_id"])')
curl -fsS -H "X-API-Key: $DAAS_API_KEY" "localhost:8000/reports/run/$RUN_ID?fmt=md"
curl -fsS -H "X-API-Key: $DAAS_API_KEY" "localhost:8000/reports/run/$RUN_ID?fmt=json"
```
