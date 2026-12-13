"""Wiarygodnosc jednego raportu B2B (C5).

Obca osoba ma w 60 s rozpoznac, ktore kwoty wchodza do wyniku i kiedy raport nie ma podstawy do porady
o rabatach. Testy ida przez realna sciezke: CSV klienta -> `read_client_csv` -> `map_dataframe` ->
walidacja `EcommerceOrder` (jak `EcommerceSource._load_client_file`) -> `transform_ecommerce` -> raport.
Dane wylacznie syntetyczne.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from app.core.models import DataStatus, EcommerceOrder
from app.reporting.generator import ReportGenerator, render_ecommerce_markdown
from app.reporting.narrative import build_narrative, template_narrative
from app.sources.csv_mapper import map_dataframe, read_client_csv
from app.transforms.ecommerce_transform import transform_ecommerce

ROOT = Path(__file__).resolve().parents[1]
PL_FIXTURE = ROOT / "data" / "fixtures" / "client_export_pl.csv"
N8N_WORKFLOW = ROOT / "n8n" / "daas_workflow.json"
HEADER = ("Nr zamówienia;Data sprzedaży;Nazwa produktu;Kategoria;Ilość;Wartość brutto;Koszt zakupu;"
          "Zysk;Rabat;Status zamówienia")


def _load(tmp_path: Path, rows: list[str], header: str = HEADER):
    """Realny loader: plik -> mapper -> walidacja modelu zamowienia (jak `_load_client_file`)."""
    p = tmp_path / "eksport.csv"
    p.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    mapped, rep = map_dataframe(read_client_csv(str(p)))
    records = [EcommerceOrder.model_validate(r).model_dump() for r in mapped.to_dict(orient="records")]
    return records, rep


def _fixture_metrics(period=None):
    mapped, _ = map_dataframe(read_client_csv(str(PL_FIXTURE)))
    records = [EcommerceOrder.model_validate(r).model_dump() for r in mapped.to_dict(orient="records")]
    return transform_ecommerce(records, period=period)


def _payload() -> dict:
    return {"run_id": "r" * 16, "pipeline": "ecommerce_demo", "client_name": None, "data_status": "LIVE_DATA",
            "source_detail": "test", "records_processed": 0, "generated_at": "2026-12-12 10:00 UTC",
            "narrative": "", "narrative_source": "TEMPLATE"}


# ---------------------------------------------------------------------------
# Pochodzenie kosztu i zysku per wiersz
# ---------------------------------------------------------------------------
def test_cost_origin_distinguishes_missing_explicit_zero_and_recovered_from_profit(tmp_path):
    records, rep = _load(tmp_path, [
        "Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;60,00 zł;;0%;Zrealizowane",   # koszt ze zrodla
        "Z-2;03.08.2026;Towar B;Inne;1;100,00 zł;0,00 zł;;0%;Zrealizowane",    # jawne zero
        "Z-3;03.08.2026;Towar C;Inne;1;100,00 zł;;30,00 zł;0%;Zrealizowane",   # koszt odzyskany z zysku
        "Z-4;03.08.2026;Towar D;Inne;1;100,00 zł;;;0%;Zrealizowane",           # brak kosztu i zysku
    ])
    by_id = {r["order_id"]: r for r in records}
    assert by_id["Z-1"]["cost_origin"] == "source" and by_id["Z-1"]["profit_origin"] == "derived"
    assert by_id["Z-2"]["cost_origin"] == "explicit_zero" and by_id["Z-2"]["cost"] == 0.0
    assert by_id["Z-3"]["cost_origin"] == "derived_from_profit" and by_id["Z-3"]["profit_origin"] == "source"
    assert by_id["Z-3"]["cost"] == pytest.approx(70.0) and by_id["Z-3"]["profit"] == pytest.approx(30.0)
    assert by_id["Z-4"]["cost_origin"] == "missing" and by_id["Z-4"]["profit_origin"] == "missing"
    assert any("bez kosztu" in w for w in rep.warnings)

    m = transform_ecommerce(records)
    assert (m.rows_cost_source, m.rows_cost_explicit_zero, m.rows_cost_derived_from_profit,
            m.rows_cost_missing) == (1, 1, 1, 1)
    assert m.rows_profit_from_source == 1


def test_missing_cost_column_marks_every_row_missing(tmp_path):
    records, _ = _load(tmp_path, ["Z-1;03.08.2026;Towar;100,00 zł;Zrealizowane"],
                       header="Nr zamówienia;Data sprzedaży;Nazwa produktu;Wartość brutto;Status zamówienia")
    assert records[0]["cost_origin"] == "missing" and records[0]["profit_origin"] == "missing"
    assert transform_ecommerce(records).rows_cost_missing == 1


# ---------------------------------------------------------------------------
# Statusy: oczekujace osobno, nierozpoznane poza wynikiem
# ---------------------------------------------------------------------------
def test_fixture_keeps_old_total_and_splits_pending_from_completed():
    m = _fixture_metrics()
    assert m.revenue_total == pytest.approx(7255.95)          # dotychczasowa suma bez zmian
    assert m.revenue_pending == pytest.approx(199.00)
    assert m.revenue_completed == pytest.approx(7056.95)
    assert m.revenue_completed + m.revenue_pending == pytest.approx(m.revenue_total)
    assert m.orders_pending == 1 and m.orders_unknown_status == 0
    assert m.orders_total == 15 and m.orders_completed == 12
    assert m.wow and m.wow["week"] == "2026-W33" and m.wow["prev_week"] == "2026-W32"


def test_unrecognized_status_is_not_counted_as_completed(tmp_path):
    records, rep = _load(tmp_path, [
        "Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;60,00 zł;;0%;Zrealizowane",
        "Z-2;03.08.2026;Towar B;Inne;1;500,00 zł;60,00 zł;;0%;W kompletacji u kuriera",
        "Z-3;03.08.2026;Towar C;Inne;1;50,00 zł;20,00 zł;;0%;",
    ])
    by_id = {r["order_id"]: r for r in records}
    assert by_id["Z-2"]["status"] == "unknown" and by_id["Z-3"]["status"] == "unknown"
    assert any("nierozpoznanym statusem" in w for w in rep.warnings)
    m = transform_ecommerce(records)
    assert m.orders_completed == 1 and m.orders_unknown_status == 2
    assert m.revenue_total == pytest.approx(100.0)            # nierozpoznane poza wynikiem
    assert m.revenue_unknown_status == pytest.approx(550.0)   # ale pokazane obok


# ---------------------------------------------------------------------------
# Powtorzone order_id
# ---------------------------------------------------------------------------
def test_repeated_order_id_is_counted_and_withholds_discount_advice(tmp_path):
    records, rep = _load(tmp_path, [
        "Z-1;03.08.2026;Regał;Meble;1;300,00 zł;400,00 zł;;40%;Zrealizowane",
        "Z-1;03.08.2026;Półka;Meble;1;80,00 zł;50,00 zł;;0%;Zrealizowane",
        "Z-2;04.08.2026;Lampa;Inne;1;100,00 zł;50,00 zł;;0%;Zrealizowane",
    ])
    assert len(records) == 2                                   # dotychczasowe zachowanie: pierwsze wystapienie
    assert any("zduplikowanych order_id" in w for w in rep.warnings)
    m = transform_ecommerce(records)
    assert m.rows_duplicate_id == 1
    assert m.revenue_duplicate_rows_dropped == pytest.approx(80.0)
    assert m.loss_orders_count == 1
    assert m.discount_advice_basis == "duplicate_ids"
    md = render_ecommerce_markdown(_payload(), m)
    assert "Zablokuj rabaty" not in md
    assert "powtórzone numery zamówień" in md


# ---------------------------------------------------------------------------
# Zakres eksportu i pokrycie tygodni
# ---------------------------------------------------------------------------
def test_unknown_export_range_keeps_wow_but_withholds_week_conclusions():
    m = _fixture_metrics()
    assert m.export_range == "unknown"
    assert {w["coverage"] for w in m.weekly} == {"unknown"}
    assert m.wow_basis == "export_range_unknown"
    md = render_ecommerce_markdown(_payload(), m)
    assert "Marża spadła" not in md and "Marża wzrosła" not in md and "Przychód spadł" not in md
    assert "zakres eksportu nie został podany" in md


def test_declared_range_marks_week_coverage():
    m = _fixture_metrics(period=(date(2026, 8, 1), date(2026, 8, 16)))
    assert m.export_range == "declared"
    cov = {w["week"]: w["coverage"] for w in m.weekly}
    assert cov == {"2026-W31": "partial", "2026-W32": "full", "2026-W33": "full"}
    assert m.wow_basis == "ok"


def test_declared_range_ending_mid_week_withholds_wow():
    m = _fixture_metrics(period=(date(2026, 8, 1), date(2026, 8, 14)))
    assert {w["week"]: w["coverage"] for w in m.weekly}["2026-W33"] == "partial"
    assert m.wow_basis == "partial_week"


# ---------------------------------------------------------------------------
# Scenariusz glowny: same oczekujace, pusty koszt, brak zakresu
# ---------------------------------------------------------------------------
PENDING_ONLY = [
    "P-1;03.08.2026;Regał;Meble;1;300,00 zł;400,00 zł;;40%;Oczekujące",
    "P-2;05.08.2026;Lampa;Inne;1;120,00 zł;;;0%;Oczekujące",
    "P-3;11.08.2026;Biurko;Meble;1;900,00 zł;600,00 zł;;10%;Oczekujące",
    "P-4;12.08.2026;Krzesło;Meble;1;450,00 zł;300,00 zł;;0%;Oczekujące",
]


def test_pending_only_missing_cost_unknown_range(tmp_path):
    records, _ = _load(tmp_path, PENDING_ONLY)
    m = transform_ecommerce(records)
    assert m.revenue_total == pytest.approx(1770.0)
    assert m.revenue_pending == pytest.approx(1770.0) and m.revenue_completed == 0.0
    assert m.orders_pending == 4 and m.orders_completed == 0
    assert m.rows_cost_missing == 1
    assert m.loss_orders_count == 1
    assert m.discount_advice_basis == "cost_missing"
    assert m.wow is not None and m.wow_basis == "export_range_unknown"

    md = render_ecommerce_markdown(_payload(), m)
    assert "Zablokuj rabaty" not in md and "floor marży" not in md
    assert "Marża spadła" not in md and "Marża wzrosła" not in md
    assert "w tym oczekujące" in md and "brak kosztu" in md
    text, source = build_narrative("ecommerce_demo", m)
    assert source == "TEMPLATE"
    assert "ograniczyć rabaty" not in text and "Brak podstawy do porady o rabatach" in text


def test_pending_only_report_is_consistent_in_json_md_html(tmp_path):
    records, _ = _load(tmp_path, PENDING_ONLY)
    m = transform_ecommerce(records)
    rep = ReportGenerator(tmp_path / "reports").write(
        "ecommerce_demo", "abcdef0123456789", DataStatus.LIVE_DATA, m, "test", len(records),
        datetime(2026, 12, 12, 10, 0))
    data = json.loads(rep.json.read_text(encoding="utf-8"))["metrics"]
    assert data["revenue_total"] == pytest.approx(1770.0) and data["revenue_pending"] == pytest.approx(1770.0)
    assert data["discount_advice_basis"] == "cost_missing" and data["wow_basis"] == "export_range_unknown"
    for path in (rep.md, rep.html):
        body = path.read_text(encoding="utf-8")
        assert "1 770,00" in body and "Zablokuj rabaty" not in body
        assert "Brak podstawy do porady o rabatach" in body


def test_llm_narrative_text_is_kept_and_reason_is_shown_next_to_it(monkeypatch, tmp_path):
    from app.reporting import narrative as nar

    records, _ = _load(tmp_path, PENDING_ONLY)
    m = transform_ecommerce(records)
    monkeypatch.setattr(nar, "_llm_narrative", lambda *a, **k: "Streszczenie modelu.")
    rep = ReportGenerator(tmp_path / "reports", llm_api_key="sk-test-synthetic").write(
        "ecommerce_demo", "abcdef0123456789", DataStatus.LIVE_DATA, m, "test", len(records),
        datetime(2026, 12, 12, 10, 0))
    assert rep.narrative_source == "LLM" and rep.narrative == "Streszczenie modelu."
    payload = json.loads(rep.json.read_text(encoding="utf-8"))
    assert any("Brak podstawy do porady o rabatach" in n for n in payload["basis_notes"])
    for path in (rep.md, rep.html):
        body = path.read_text(encoding="utf-8")
        assert "Streszczenie modelu." in body and "Brak podstawy do porady o rabatach" in body


def test_basis_ok_keeps_discount_advice(tmp_path):
    records, _ = _load(tmp_path, [
        "Z-1;03.08.2026;Regał;Meble;1;300,00 zł;400,00 zł;;40%;Zrealizowane",
        "Z-2;04.08.2026;Lampa;Inne;1;100,00 zł;50,00 zł;;0%;Zrealizowane",
    ])
    m = transform_ecommerce(records)
    assert m.discount_advice_basis == "ok"
    assert "Zablokuj rabaty > 20% na **Regał**" in render_ecommerce_markdown(_payload(), m)
    assert "ograniczyć rabaty" in template_narrative("ecommerce_demo", m)


def test_loss_without_deep_discount_has_no_discount_advice(tmp_path):
    records, _ = _load(tmp_path, ["Z-1;03.08.2026;Regał;Meble;1;300,00 zł;400,00 zł;;0%;Zrealizowane"])
    m = transform_ecommerce(records)
    assert m.loss_orders_count == 1 and m.discount_advice_basis == "loss_without_deep_discount"
    assert "Zablokuj rabaty" not in render_ecommerce_markdown(_payload(), m)


# ---------------------------------------------------------------------------
# n8n: alert marzowy i przychodowy tylko przy podstawie
# ---------------------------------------------------------------------------
def test_n8n_alert_requires_wow_basis():
    wf = json.loads(N8N_WORKFLOW.read_text(encoding="utf-8"))
    code = next(n["parameters"]["jsCode"] for n in wf["nodes"] if n["name"] == "Format report")
    assert "wowOk" in code and "m.wow_basis === 'ok'" in code
    assert "(wowOk && m.wow.margin_delta_pp <= -3)" in code


def test_polish_l_in_status_is_recognized(tmp_path):
    """„ł” ginęło w normalizacji: „Wysłane” i „Nieopłacone” trafiały do completed tylko przez wartość domyślną."""
    records, rep = _load(tmp_path, [
        "Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;60,00 zł;;0%;Wysłane",
        "Z-2;03.08.2026;Towar B;Inne;1;100,00 zł;60,00 zł;;0%;Nieopłacone",
    ])
    assert [r["status"] for r in records] == ["completed", "pending"]
    assert not any("nierozpoznanym statusem" in w for w in rep.warnings)
