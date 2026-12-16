"""Raport EN z fixtures/client_export_pl.csv nie zawiera polskich napisow interfejsu.

Kwoty i daty ida za locale. PL zostaje przy `7 255,95` (13 z 15 wierszy wchodzi do przychodu:
completed + pending; refund i cancel sa poza P&L). Sumy liczbowe sa te same w obu jezykach.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from app.core.models import DataStatus, UkscMetrics
from app.reporting.generator import ReportGenerator
from app.reporting.safe import md_text
from app.sources.csv_mapper import map_dataframe, read_client_csv
from app.transforms.ecommerce_transform import transform_ecommerce
from tests.conftest import PROJECT_ROOT

FIXTURE = PROJECT_ROOT / "data" / "fixtures" / "client_export_pl.csv"
_DIACRITICS = set("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")
# Napisy interfejsu bez znakow diakrytycznych. Dane klienta (nazwy produktow) sa wycinane wczesniej.
_POLISH_UI = (
    "WNIOSEK", "PRAKTYCZNE", "WNIOSKI", "Metryki zbiorcze", "Streszczenie", "wygenerowano",
    "brak danych", "n/d", "zł", "zysk", "koszt", "rabat", "strata", "mediana", "Tydzień",
    "zamów", "przychód", "marża", "źródło", "rekordów",
)


def _metrics(language: str):
    mapped, _ = map_dataframe(read_client_csv(str(FIXTURE)))
    return transform_ecommerce(mapped.to_dict(orient="records"), language=language)


def _render(tmp_path: Path, language: str):
    metrics = _metrics(language)
    gen = ReportGenerator(tmp_path / language)
    report = gen.write(
        "ecommerce_demo", "abcdef0123456789", DataStatus.LIVE_DATA, metrics,
        "client file: client_export_pl.csv (15/15 rows, mapping confidence 1.0)",
        15, datetime(2026, 8, 16, 7, 0),
        client_name="Demo Shop", language=language)
    return metrics, report


def _ui(text: str, metrics) -> str:
    gone: list[str] = []
    rows = list(metrics.top_products) + list(metrics.top_categories) + list(metrics.loss_orders) + list(metrics.anomalies)
    for row in rows:
        for key in ("product", "category", "order_id"):
            value = row.get(key)
            if isinstance(value, str) and len(value) >= 2:
                gone.append(value)
                gone.append(md_text(value))
    for value in sorted(set(gone), key=len, reverse=True):
        text = text.replace(value, " ")
    return text


def test_fixture_totals_match_across_locales_and_the_known_case(tmp_path):
    pl, pl_report = _render(tmp_path, "pl")
    en, en_report = _render(tmp_path, "en")
    # 12 completed + 1 pending = 13 wierszy w P&L; 1 refund + 1 cancel zostaja poza suma.
    pending = pl.orders_total - pl.orders_completed - pl.orders_refunded - pl.orders_cancelled
    assert pl.orders_total == en.orders_total == 15
    assert pl.orders_completed + pending == 13
    assert pl.revenue_total == en.revenue_total == 7255.95
    assert pl.cost_total == en.cost_total
    assert pl.profit_total == en.profit_total
    assert pl.margin_pct == en.margin_pct
    pl_md = pl_report.md.read_text(encoding="utf-8")
    en_md = en_report.md.read_text(encoding="utf-8")
    assert "7 255,95" in pl_md and "przychód **7 255,95**" in pl_md
    assert "7,255.95" in en_md and "7 255,95" not in en_md


def test_english_report_has_no_polish_ui_in_md_json_or_html(tmp_path):
    metrics, report = _render(tmp_path, "en")
    md = report.md.read_text(encoding="utf-8")
    html = report.html.read_text(encoding="utf-8")
    payload = json.loads(report.json.read_text(encoding="utf-8"))
    assert md.startswith("# E-Commerce B2B Sales Report")
    assert "## VERDICT" in md and "## PRACTICAL TAKEAWAYS" in md
    assert "HEALTHY MARGIN" in md
    assert "<html lang=\"en\">" in html and "Summary" in html and "generated " in html
    assert payload["narrative"] and "Recommendation:" in payload["narrative"]
    for note in payload["metrics"]["anomalies"]:
        assert note["note"]
    visible = "\n".join((md, html, payload["narrative"], *(a["note"] for a in payload["metrics"]["anomalies"])))
    ui = _ui(visible, metrics)
    leaked = sorted({ch for ch in ui if ch in _DIACRITICS})
    assert leaked == [], ui
    for token in _POLISH_UI:
        assert token not in ui, token
    assert not re.search(r"\d \d{3},\d{2}", ui)


def test_uksc_report_stays_polish_when_the_requested_language_is_english(tmp_path):
    metrics = UkscMetrics(
        host="host-1", collected_at_utc=datetime(2026, 8, 16, 7, 0), is_admin_run=True,
        checks_total=2, passed=1, failed=1, warned=0, manual=0, na_no_admin=0, errors=0,
        coverage_pct=100.0, pass_pct=50.0, by_article=[], failed_controls=[], manual_controls=[])
    report = ReportGenerator(tmp_path / "uksc").write(
        "uksc_evidence", "abcdef0123456789", DataStatus.MOCK_DATA, metrics, "fixture", 2,
        datetime(2026, 8, 16, 7, 0), language="en")
    md = report.md.read_text(encoding="utf-8")
    html = report.html.read_text(encoding="utf-8")
    assert md.startswith("# Raport statusu UKSC")
    assert "Stacja host-1" in md and "Host host-1" not in md
    assert '<html lang="pl">' in html and "Streszczenie" in html
    assert "Summary" not in html and "generated " not in html


def test_polish_fixture_report_keeps_the_existing_sentences(tmp_path):
    _metrics_pl, report = _render(tmp_path, "pl")
    md = report.md.read_text(encoding="utf-8")
    assert md.startswith("# Raport sprzedaży e-commerce B2B")
    assert "## WNIOSEK" in md and "## PRAKTYCZNE WNIOSKI" in md
    assert "**MARŻA ZDROWA** — marża **30,26 %**, przychód **7 255,95**" in md
    assert "Zablokuj rabaty > 20% na **Regał biurowy**" in md
    assert "sekcja „Tydzień do tygodnia”" in md
    html = report.html.read_text(encoding="utf-8")
    assert "<html lang=\"pl\">" in html
    assert "Streszczenie" in html and "wygenerowano " in html
    assert "raport wygenerowany automatycznie" in html
