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

The response also reported `rows: 15`, `confidence: 1.0` and `ready: true`. `unmapped_columns` was empty and `profit` was generated as revenue minus cost. The mapper in [`app/sources/csv_mapper.py`](../app/sources/csv_mapper.py) normalizes each header (lowercase, no diacritics, no spaces) and looks it up in an alias list for each engine field, first as an exact match, then as a partial match.

## Step 2: one call runs the pipeline

`POST /run` with the `run_payload` from the upload response returned:

- `run_status`: `SUCCESS`
- `data_status`: `LIVE_DATA`
- `records_processed`: `15`
- `narrative_source`: `TEMPLATE`
- `error`: `null`

The report is then available from `GET /reports/ecommerce_demo/latest` with `fmt=md`, `fmt=json` or `fmt=html`. The flow is described in the [README](../README.md).

## Step 3: what the report says

Three figures, as the report prints them:

| Label | Value |
|---|---|
| Przychód | 7 255,95 |
| Marża | 30,26 % |
| Średni rabat | 8,46 % |

One of the report's own "practical takeaways" lines:

> Zablokuj rabaty > 20% na **Regał biurowy** — każde takie zamówienie kończy się stratą.

It means: block discounts above 20% on this product, because such orders are sold at a loss. In this file one order shows it: order `2026/08/0009` had a 40 % discount and a profit of -50,60.

Statuses are treated differently. The report counts 12 completed, 1 refunded and 1 cancelled order. The mapper reads `Wysłane` as completed, so the 12 are 11 `Zrealizowane` rows plus 1 `Wysłane` row. The 15th order is `Oczekujące` (pending). It is in none of the three counts and still counts toward revenue. The revenue of 7 255,95 equals the 15 rows minus the `Zwrot` row (349,00) and the `Anulowane` row (178,00). The rules are in [`app/transforms/ecommerce_transform.py`](../app/transforms/ecommerce_transform.py) and [`app/sources/csv_mapper.py`](../app/sources/csv_mapper.py).

## Two design decisions

**A. A missing live source falls back to a fixture and says so.** When a source key is missing, the pipeline does not fail. It runs on sample data and sets `data_status` to `MOCK_DATA`. The report header shows the label. If a source file cannot be used, the status is `BLOCKED_MISSING_SECRET`. See [`app/sources/ecommerce_source.py`](../app/sources/ecommerce_source.py), [`app/core/config.py`](../app/core/config.py) and [`docs/DEPLOY.md`](DEPLOY.md). The alternative not taken is to fail with an error. The cost: a run can succeed on sample data, so a reader who skips the label may take demo numbers for real ones.

**B. Columns are detected by header aliases, not by per-client configuration.** It buys onboarding without a mapping step: a new export works if its headers are known (Polish and English aliases). Its limit is the input shape. The mapper targets the order-level e-commerce schema and needs an order id (or a way to generate one), a date and a revenue column. A header that no alias matches ends up in `unmapped_columns`. See [`app/sources/csv_mapper.py`](../app/sources/csv_mapper.py) and [`docs/pilot/INPUT_REQUIREMENTS_PL.md`](pilot/INPUT_REQUIREMENTS_PL.md). The alternative not taken is a mapping file written per client.

## Limits

- The data is synthetic. No client data was used.
- Every number on this page comes from one small file with 15 orders and three weeks.
- The mapper supports one input schema: e-commerce orders, as CSV or XLSX.
- The report text is generated from a template here (`narrative_source`: `TEMPLATE`).
- This page makes no performance claims.

## Reproduce it

From a fresh clone, Python 3.12.3, run on 2026-11-30:

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock && pip install --no-deps -e .
export DAAS_API_KEY="$(openssl rand -hex 32)"
export DUCKDB_PATH=/tmp/daas-demo/daas.duckdb REPORTS_DIR=/tmp/daas-demo/reports
python -m app.main &
curl -s -H "X-API-Key: $DAAS_API_KEY" -F "file=@data/fixtures/client_export_pl.csv" -F "client_name=Demo Shop" localhost:8000/upload
curl -s -X POST localhost:8000/run -H "X-API-Key: $DAAS_API_KEY" -H "Content-Type: application/json" -d '{"pipeline":"ecommerce_demo","upload_id":"<upload_id from the upload response>","client_name":"Demo Shop"}'
curl -s -H "X-API-Key: $DAAS_API_KEY" "localhost:8000/reports/ecommerce_demo/latest?fmt=md"
curl -s -H "X-API-Key: $DAAS_API_KEY" "localhost:8000/reports/ecommerce_demo/latest?fmt=json"
```
