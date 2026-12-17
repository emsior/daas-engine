"""Wiarygodnosc jednego raportu B2B (C5).

Obca osoba ma w 60 s rozpoznac, ktore kwoty wchodza do wyniku, kiedy zysk i marza sa nieokreslone i kiedy
porownanie tygodni nie ma podstawy. Raport nie formuluje porad o rabatach (C6: odbior Codexa #49). Testy ida przez realna sciezke: CSV klienta -> `read_client_csv` -> `map_dataframe` ->
walidacja `EcommerceOrder` (jak `EcommerceSource._load_client_file`) -> `transform_ecommerce` -> raport.
Dane wylacznie syntetyczne.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app.core.models import DataStatus, EcommerceOrder
from app.reporting.fmt import loss_orders_pl
from app.reporting.generator import ReportGenerator, render_ecommerce_markdown
from app.reporting.narrative import basis_notes, template_narrative
from app.reporting.safe import md_text
from app.sources.csv_mapper import AmbiguousImportError, map_dataframe, read_client_csv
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


def _fixture_metrics(period=None, export=None):
    mapped, _ = map_dataframe(read_client_csv(str(PL_FIXTURE)))
    records = [EcommerceOrder.model_validate(r).model_dump() for r in mapped.to_dict(orient="records")]
    return transform_ecommerce(records, period=period, export_coverage=export)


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
# C6 / pkt 1: brak kosztu i zysku = NULL, zysk i marza n/d na kazdym poziomie
# ---------------------------------------------------------------------------
# 3–9.08 po 100 / koszt 80 (zrealizowane), 10–14.08 po 100 bez kosztu i zysku (oczekujace).
CODEX_C = ([f"C-{d:02d};{d:02d}.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane" for d in range(3, 10)]
           + [f"C-{d:02d};{d:02d}.08.2026;Towar;Inne;1;100,00 zł;;;0%;Oczekujące" for d in range(10, 15)])


def test_missing_cost_rows_keep_null_cost_and_profit(tmp_path):
    records, rep = _load(tmp_path, CODEX_C)
    missing = [r for r in records if r["status"] == "pending"]
    assert len(missing) == 5
    assert all(r["cost"] is None and r["profit"] is None and r["cost_origin"] == "missing" for r in missing)
    assert any("pozostają puste" in w for w in rep.warnings)


def test_missing_cost_makes_profit_and_margin_undetermined_everywhere(tmp_path):
    records, _ = _load(tmp_path, CODEX_C)
    m = transform_ecommerce(records, export_coverage=(date(2026, 8, 3), date(2026, 8, 16)))
    assert m.revenue_total == pytest.approx(1200.0) and m.rows_cost_missing == 5
    assert m.profit_total is None and m.cost_total is None and m.margin_pct is None
    weeks = {w["week"]: w for w in m.weekly}
    assert weeks["2026-W32"]["profit"] == pytest.approx(140.0) and weeks["2026-W32"]["margin_pct"] == 20.0
    assert weeks["2026-W33"]["profit"] is None and weeks["2026-W33"]["margin_pct"] is None
    assert m.wow["profit"] is None and m.wow["profit_delta_pct"] is None
    assert m.wow["margin_pct"] is None and m.wow["margin_delta_pp"] is None
    assert m.wow_basis == "unverified_data"                       # W33: oczekujace bez kosztu
    assert m.top_categories[0]["profit"] is None and m.top_categories[0]["margin_pct"] is None
    assert m.top_products[0]["profit"] is None
    assert m.loss_orders_count == 0 and m.discount_advice_basis == "cost_missing"

    md = render_ecommerce_markdown(_payload(), m)
    assert "MARŻA NIEOKREŚLONA" in md and "MARŻA ZDROWA" not in md
    assert "| Zysk | n/d |" in md and "| Koszt | n/d |" in md
    assert "Zysk i marża nieokreślone" in md
    text = template_narrative("ecommerce_demo", m)
    assert "utrzymać politykę" not in text and "nieokreślone" in text and "uzupełnić koszty" in text


def test_missing_cost_with_no_loss_rows_still_withholds_profit_in_json(tmp_path):
    records, _ = _load(tmp_path, CODEX_C)
    m = transform_ecommerce(records)
    rep = ReportGenerator(tmp_path / "reports").write(
        "ecommerce_demo", "abcdef0123456789", DataStatus.LIVE_DATA, m, "test", len(records),
        datetime(2026, 12, 12, 10, 0))
    data = json.loads(rep.json.read_text(encoding="utf-8"))["metrics"]
    assert data["profit_total"] is None and data["margin_pct"] is None
    assert [w["profit"] for w in data["weekly"]][-1] is None
    for path in (rep.md, rep.html):
        body = path.read_text(encoding="utf-8")
        assert "MARŻA ZDROWA" not in body and "utrzymać politykę" not in body


def test_missing_cost_rows_are_null_in_duckdb(tmp_path):
    pytest.importorskip("duckdb")
    from app.storage.duckdb_client import DuckDBClient

    records, _ = _load(tmp_path, CODEX_C)
    db = DuckDBClient(tmp_path / "t.duckdb")
    db.write_ecommerce_orders("run-c", records, "LIVE_DATA")
    stored = db.read_ecommerce_orders("run-c")
    pend = stored[stored["status"] == "pending"]
    assert len(pend) == 5 and pend["cost"].isna().all() and pend["profit"].isna().all()


def test_explicit_zero_and_derivable_cost_still_give_numbers(tmp_path):
    records, _ = _load(tmp_path, [
        "Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;0,00 zł;;0%;Zrealizowane",   # jawne zero
        "Z-2;04.08.2026;Towar B;Inne;1;100,00 zł;;30,00 zł;0%;Zrealizowane",  # koszt z zysku
    ])
    m = transform_ecommerce(records)
    assert m.profit_total == pytest.approx(130.0) and m.margin_pct == pytest.approx(65.0)


# ---------------------------------------------------------------------------
# Pkt 1: porady o rabatach — nigdy nakaz; znane straty do sprawdzenia
# ---------------------------------------------------------------------------
def test_losses_are_listed_for_review_without_discount_advice(tmp_path):
    records, _ = _load(tmp_path, [
        "Z-1;03.08.2026;Regał;Meble;1;300,00 zł;400,00 zł;;40%;Zrealizowane",
        "Z-2;04.08.2026;Regał;Meble;1;300,00 zł;380,00 zł;;35%;Zrealizowane",
        "Z-3;05.08.2026;Lampa;Inne;1;100,00 zł;120,00 zł;;0%;Zrealizowane",
        "Z-4;05.08.2026;Lampa;Inne;1;100,00 zł;50,00 zł;;0%;Zrealizowane",
    ])
    m = transform_ecommerce(records)
    assert m.discount_advice_basis == "no_causal_basis"
    assert m.loss_review == {"known_loss_orders": 3, "known_loss_total": -200.0, "deep_discount_loss_orders": 2,
                             "deep_discount_loss_total": -180.0, "discount_threshold_pct": 20}
    md = render_ecommerce_markdown(_payload(), m)
    text = template_narrative("ecommerce_demo", m)
    for body in (md, text):
        assert "Zablokuj" not in body and "ograniczyć rabaty" not in body and "floor marży" not in body
        assert "3 zamówienia stratne" in body and "-200,00" in body
    assert "Do sprawdzenia: 3 zamówienia stratne" in md and "nie dowodzi przyczyny" in md
    assert "do sprawdzenia" in text and "bez wniosku o przyczynie" in text   # streszczenie odsyła do podstawy


def test_single_loss_is_review_only(tmp_path):
    records, _ = _load(tmp_path, ["Z-1;03.08.2026;Regał;Meble;1;300,00 zł;400,00 zł;;40%;Zrealizowane"])
    m = transform_ecommerce(records)
    assert m.loss_orders_count == 1 and m.loss_review["deep_discount_loss_orders"] == 1
    assert "Zablokuj" not in render_ecommerce_markdown(_payload(), m)


def test_loss_counts_only_rows_with_known_cost(tmp_path):
    records, _ = _load(tmp_path, [
        "Z-1;03.08.2026;Regał;Meble;1;300,00 zł;400,00 zł;;40%;Zrealizowane",
        "Z-2;04.08.2026;Lampa;Inne;1;100,00 zł;;;0%;Zrealizowane",
    ])
    m = transform_ecommerce(records)
    assert m.loss_orders_count == 1 and m.loss_orders_total == pytest.approx(-100.0)
    assert m.discount_advice_basis == "cost_missing" and m.profit_total is None
    assert all(a["order_id"] != "Z-2" or a["type"] == "REVENUE_OUTLIER" for a in m.anomalies)


def test_llm_payload_has_null_profit_and_rules(tmp_path):
    from app.reporting import narrative as nar

    m = transform_ecommerce(_load(tmp_path, CODEX_C)[0])
    sent = nar._compact(m)
    assert sent["profit_total"] is None and sent["margin_pct"] is None and sent.get("loss_review") is None
    assert "nie oceniaj zysku ani marży" in nar.SYSTEM_PROMPT and "Nie formułuj nakazów" in nar.SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# Pkt 2: powtorzony numer zamowienia odrzuca import przed zapisem
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("amounts", [("65,00", "35,00"), ("35,00", "65,00")])
def test_repeated_order_id_rejects_import_in_any_order(tmp_path, amounts):
    rows = [f"ZAM-777;03.08.2026;Towar;Inne;1;{a} zł;10,00 zł;;0%;Zrealizowane" for a in amounts]
    with pytest.raises(AmbiguousImportError) as exc:
        _load(tmp_path, rows + ["ZAM-778;04.08.2026;Towar;Inne;1;50,00 zł;10,00 zł;;0%;Zrealizowane"])
    msg = str(exc.value)
    assert "2 wierszy ma powtórzony numer zamówienia" in msg and "odrzucony" in msg
    assert "ZAM-777" not in msg and "777" not in msg
    assert isinstance(exc.value, ValueError)


# ---------------------------------------------------------------------------
# C7 / pkt 1: potwierdzenie zakresu eksportu kolumnami export_start/export_end (bez zmian API)
# ---------------------------------------------------------------------------
EXP_HEADER = HEADER + ";export_start;export_end"


def _d(day: date) -> str:
    return day.strftime("%d.%m.%Y")


def _rows(days, cost="80,00 zł", status="Zrealizowane", rev="100,00 zł", export=None, tag="R"):
    """Jeden wiersz na dzien; `days` = lista dat; `export` = (od, do) jako tekst ISO dopisany do kazdego wiersza."""
    tail = f";{export[0]};{export[1]}" if export else ""
    return [f"{tag}-{d.isoformat()};{_d(d)};Towar;Inne;1;{rev};{cost};;0%;{status}{tail}" for d in days]


def _span(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


AUG3, AUG9, AUG10, AUG16 = date(2026, 8, 3), date(2026, 8, 9), date(2026, 8, 10), date(2026, 8, 16)
EXP_AUG = ("2026-08-03", "2026-08-16")


def _control_rows(export=EXP_AUG):
    """Kontrola: 3–9.08 po 100/80, 10–16.08 po 100/85, completed -> marza 20% -> 15%."""
    return (_rows(_span(AUG3, AUG9), export=export)
            + _rows(_span(AUG10, AUG16), cost="85,00 zł", export=export))


def _metrics(tmp_path, rows, header=EXP_HEADER, **kw):
    records, rep = _load(tmp_path, rows, header=header)
    return transform_ecommerce(records, **kw), records, rep


def test_export_columns_confirm_coverage_without_api_parameter(tmp_path):
    m, records, rep = _metrics(tmp_path, _control_rows())
    assert {(r["export_start"], r["export_end"]) for r in records} == {(AUG3, AUG16)}
    assert "export_start" not in rep.mapping.values() and "export_start" not in rep.unmapped_columns
    assert m.export_coverage == "confirmed" and (m.export_from, m.export_to) == EXP_AUG
    assert m.wow_basis == "ok" and m.wow["partial_week"] is False
    assert (m.wow["margin_prev"], m.wow["margin_pct"], m.wow["margin_delta_pp"]) == (20.0, 15.0, -5.0)
    assert "Marża spadła o 5,0 pp" in render_ecommerce_markdown(_payload(), m)


@pytest.mark.parametrize("rows,reason", [
    ([_control_rows()[0].replace(";2026-08-03;2026-08-16", ";2026-08-03;2026-08-17"), *_control_rows()[1:]],
     "różne daty"),
    ([*_control_rows()[:-1], _control_rows()[-1].rsplit(";", 2)[0] + ";;"], "puste albo nieczytelne"),
    ([r.replace(";2026-08-03;2026-08-16", ";03.08.2026;16.08.2026") for r in _control_rows()], "nieczytelne"),
    (_control_rows(export=("2026-08-04", "2026-08-16")), "poza zakresem"),
    (_control_rows(export=("2026-08-16", "2026-08-03")), "początek po końcu"),
    ([*_control_rows(), "R-x;31.02.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane;2026-08-03;2026-08-16"],
     "pominiętych"),
])
def test_contradictory_or_rejected_rows_block_confirmation(tmp_path, rows, reason):
    m, _, rep = _metrics(tmp_path, rows)
    assert m.export_coverage == "unconfirmed" and m.wow_basis == "export_coverage_unconfirmed"
    assert any("Zakres eksportu niepotwierdzony" in w and reason in w for w in rep.warnings), rep.warnings


def test_only_full_column_names_count(tmp_path):
    header = HEADER + ";export start;eksport_end"
    m, _, _ = _metrics(tmp_path, _control_rows(), header=header)
    assert m.export_coverage == "unconfirmed"


def test_one_export_column_is_not_a_confirmation(tmp_path):
    rows = [r.rsplit(";", 1)[0] for r in _control_rows()]
    m, _, rep = _metrics(tmp_path, rows, header=HEADER + ";export_start")
    assert m.export_coverage == "unconfirmed" and any("brak kolumny export_end" in w for w in rep.warnings)


def test_run_period_only_narrows_confirmed_coverage(tmp_path):
    records, _ = _load(tmp_path, _control_rows(), header=EXP_HEADER)
    narrowed = [r for r in records if r["date"] <= date(2026, 8, 14)]      # jak filtr runu do 14.08
    m = transform_ecommerce(narrowed, period=(AUG3, date(2026, 8, 14)))
    assert m.export_coverage == "confirmed" and m.weekly[-1]["coverage"] == "partial"
    assert m.wow_basis == "partial_week"


def test_run_period_filter_alone_does_not_confirm_export_coverage():
    m = _fixture_metrics(period=(date(2026, 8, 1), date(2026, 8, 16)))
    assert m.period_from == "2026-08-01" and m.export_coverage == "unconfirmed"
    assert m.wow_basis == "export_coverage_unconfirmed"
    md = render_ecommerce_markdown(_payload(), m)
    assert "Marża spadła" not in md and "Przychód spadł" not in md
    assert "nie potwierdza zakresu eksportu" in md and "nie został osobno potwierdzony" in md


def test_sunday_without_sales_keeps_week_full(tmp_path):
    days = [d for d in _span(AUG10, AUG16) if d != AUG16]                   # niedziela 16.08 bez sprzedazy
    rows = _rows(_span(AUG3, AUG9), export=EXP_AUG) + _rows(days, cost="85,00 zł", export=EXP_AUG)
    m, _, _ = _metrics(tmp_path, rows)
    assert m.weekly[-1]["days"] == 6 and m.weekly[-1]["coverage"] == "full"
    assert m.wow["partial_week"] is False and m.wow_basis == "ok"


def test_year_boundary_weeks_are_adjacent(tmp_path):
    exp = ("2026-12-28", "2027-01-10")
    rows = (_rows(_span(date(2026, 12, 28), date(2027, 1, 3)), export=exp)
            + _rows(_span(date(2027, 1, 4), date(2027, 1, 10)), cost="85,00 zł", export=exp))
    m, _, _ = _metrics(tmp_path, rows)
    assert (m.wow["prev_week"], m.wow["week"]) == ("2026-W53", "2027-W01")
    assert m.wow_basis == "ok" and m.wow["margin_delta_pp"] == -5.0


def test_gap_week_w32_w34_has_no_basis(tmp_path):
    exp = ("2026-08-03", "2026-08-23")
    rows = _rows(_span(AUG3, AUG9), export=exp) + _rows(_span(date(2026, 8, 17), date(2026, 8, 23)), export=exp)
    m, _, _ = _metrics(tmp_path, rows)
    assert (m.wow["prev_week"], m.wow["week"]) == ("2026-W32", "2026-W34")
    assert m.wow_basis == "weeks_not_adjacent"


def test_empty_last_export_week_has_no_basis(tmp_path):
    m, _, _ = _metrics(tmp_path, _control_rows(export=("2026-08-03", "2026-08-23")))
    assert m.wow["week"] == "2026-W33" and m.wow_basis == "last_week_not_range_end"


def test_confirmed_coverage_marks_weeks():
    m = _fixture_metrics(export=(date(2026, 8, 1), date(2026, 8, 16)))
    cov = {w["week"]: w["coverage"] for w in m.weekly}
    assert cov == {"2026-W31": "partial", "2026-W32": "full", "2026-W33": "full"}


@pytest.mark.parametrize("second,reason", [
    ([*_rows(_span(AUG10, AUG16)[:-1], export=EXP_AUG),
      *_rows([AUG16], status="Oczekujące", export=EXP_AUG)], "mixed pending"),
    ([*_rows(_span(AUG10, AUG16)[:-1], export=EXP_AUG),
      *_rows([AUG16], status="W kompletacji u kuriera", export=EXP_AUG)], "unknown status"),
    (_rows(_span(AUG10, AUG16), cost="", export=EXP_AUG), "missing cost"),
    (_rows(_span(AUG10, AUG16), status="Oczekujące", export=EXP_AUG), "pending-only"),
])
def test_unverified_week_data_has_no_basis(tmp_path, second, reason):
    m, _, _ = _metrics(tmp_path, _rows(_span(AUG3, AUG9), export=EXP_AUG) + second)
    assert m.wow_basis == "unverified_data", reason


def test_missing_status_column_has_no_basis(tmp_path):
    header = "Nr zamówienia;Data sprzedaży;Nazwa produktu;Kategoria;Ilość;Wartość brutto;Koszt zakupu;export_start;export_end"
    rows = [f"S-{d.day};{_d(d)};Towar;Inne;1;100,00 zł;80,00 zł;2026-08-03;2026-08-16" for d in _span(AUG3, AUG16)]
    m, records, _ = _metrics(tmp_path, rows, header=header)
    assert {r["status_origin"] for r in records} == {"generated"}
    assert m.rows_status_generated == 14 and m.wow_basis == "unverified_data"


def test_week_without_cost_then_cost_has_no_false_margin_drop(tmp_path):
    rows = _rows(_span(AUG3, AUG9), cost="", export=EXP_AUG) + _rows(_span(AUG10, AUG16), cost="85,00 zł", export=EXP_AUG)
    m, _, _ = _metrics(tmp_path, rows)
    assert m.wow["margin_delta_pp"] is None and m.wow_basis == "unverified_data"


# ---------------------------------------------------------------------------
# C7 / pkt 2: raport e-commerce z danych klienta nigdy nie bierze tekstu z LLM
# ---------------------------------------------------------------------------
def _write(tmp_path, m, status, n=1):
    return ReportGenerator(tmp_path / f"reports-{status.value}", llm_api_key="sk-test-synthetic").write(
        "ecommerce_demo", "abcdef0123456789", status, m, "test", n, datetime(2026, 12, 12, 10, 0))


@pytest.mark.parametrize("rows", [CODEX_C, None], ids=["missing-cost", "complete-control"])
def test_live_ecommerce_report_never_calls_llm(monkeypatch, tmp_path, rows):
    from app.reporting import narrative as nar

    calls = []
    monkeypatch.setattr(nar, "_llm_narrative", lambda *a, **k: calls.append(1) or "Utrzymaj rabaty.")
    if rows is None:
        m, _, _ = _metrics(tmp_path, _control_rows())
    else:
        m = transform_ecommerce(_load(tmp_path, rows)[0])
    rep = _write(tmp_path, m, DataStatus.LIVE_DATA)
    assert calls == [] and rep.narrative_source == "TEMPLATE" and "Utrzymaj rabaty" not in rep.narrative
    for path in (rep.md, rep.html, rep.json):
        assert "Utrzymaj rabaty" not in path.read_text(encoding="utf-8")


def test_mock_ecommerce_report_keeps_llm_opt_in(monkeypatch, tmp_path):
    from app.reporting import narrative as nar

    monkeypatch.setattr(nar, "_llm_narrative", lambda *a, **k: "Streszczenie modelu.")
    m = transform_ecommerce(_load(tmp_path, CODEX_C)[0])
    rep = _write(tmp_path, m, DataStatus.MOCK_DATA)
    assert rep.narrative_source == "LLM" and rep.narrative == "Streszczenie modelu."
    body = rep.md.read_text(encoding="utf-8")
    assert "Streszczenie modelu." in body and "Zysk i marża nieokreślone" in body


def test_unknown_status_or_cost_never_says_healthy_margin(tmp_path):
    rows = ["Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;50,00 zł;;0%;Zrealizowane",
            "Z-2;03.08.2026;Towar B;Inne;1;500,00 zł;50,00 zł;;0%;W kompletacji u kuriera"]
    m = transform_ecommerce(_load(tmp_path, rows)[0])
    md = render_ecommerce_markdown(_payload(), m)
    assert m.margin_pct == 50.0 and "MARŻA ZDROWA" not in md and "MARŻA NIEZWERYFIKOWANA" in md
    m2 = transform_ecommerce(_load(tmp_path, CODEX_C)[0])
    assert "MARŻA ZDROWA" not in render_ecommerce_markdown(_payload(), m2)


# ---------------------------------------------------------------------------
# C7 / pkt 3: n8n — wykonanie kodu "Format report" w Node na metrykach z transformacji
# ---------------------------------------------------------------------------
NODE = shutil.which("node")

_N8N_RUNNER = """
const fs = require('fs');
const wf = JSON.parse(fs.readFileSync(process.argv[1], 'utf8'));
const code = wf.nodes.find(n => n.name === 'Format report').parameters.jsCode;
const items = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = new Function('$input', code)({ all: () => items.map(json => ({ json })) });
process.stdout.write(JSON.stringify(out.map(o => [o.json.needs_attention, o.json.summary_markdown])));
"""


def _n8n_full(*results: dict) -> list[list]:
    proc = subprocess.run(  # noqa: S603 -- lokalny Node, staly kod testu, syntetyczne dane
        [NODE, "-e", _N8N_RUNNER, str(N8N_WORKFLOW)], input=json.dumps(list(results)),
        capture_output=True, text=True, check=True, timeout=30)
    return json.loads(proc.stdout)


def _n8n(*results: dict) -> list[bool]:
    return [flag for flag, _ in _n8n_full(*results)]


def _run_json(m=None, **extra) -> dict:
    metrics = json.loads(m.model_dump_json()) if m is not None else {}
    return {"pipeline": "ecommerce_demo", "run_id": "r", "run_status": "SUCCESS", "data_status": "LIVE_DATA",
            "records_processed": 1, "execution_time_sec": 0, "metrics": metrics, **extra}


@pytest.mark.skipif(NODE is None, reason="brak Node.js")
def test_n8n_alerts_only_on_verified_weeks(tmp_path):
    control, _, _ = _metrics(tmp_path, _control_rows())
    no_cost, _, _ = _metrics(tmp_path, _rows(_span(AUG3, AUG9), cost="", export=EXP_AUG)
                             + _rows(_span(AUG10, AUG16), cost="85,00 zł", export=EXP_AUG))
    unconfirmed, _, _ = _metrics(tmp_path, _control_rows(export=None), header=HEADER)
    assert _n8n(_run_json(control), _run_json(no_cost), _run_json(unconfirmed)) == [True, False, False]


@pytest.mark.skipif(NODE is None, reason="brak Node.js")
def test_n8n_requires_literal_false_and_real_numbers():
    def wow(**kw):
        return {"wow": {"week": "2026-W33", "prev_week": "2026-W32", "revenue_delta_pct": 0, "margin_delta_pp": 0,
                        "partial_week": False, **kw}}
    cases = [
        ({"wow_basis": "ok", **wow(margin_delta_pp=-5)}, True),             # kontrola: 20% -> 15%
        ({"wow_basis": "ok", **wow(revenue_delta_pct=-15)}, True),          # prog przychodu
        ({"wow_basis": "ok", **wow(margin_delta_pp=-2.9)}, False),
        ({"wow_basis": "ok", **wow(margin_delta_pp=-4, partial_week=True)}, False),
        ({"wow_basis": "ok", **wow(margin_delta_pp=-4, partial_week="false")}, False),
        ({"wow_basis": "ok", **wow(margin_delta_pp=-4, partial_week=None)}, False),
        ({"wow_basis": "ok", "wow": {"week": "W", "prev_week": "V", "margin_delta_pp": -4}}, False),
        (wow(margin_delta_pp=-4), False),                                   # brak pola wow_basis
        ({"wow_basis": "ok", **wow(margin_delta_pp="-4")}, False),          # napis to nie liczba
        ({"wow_basis": "ok", **wow(revenue_delta_pct="-20.0")}, False),
        ({"wow_basis": "ok", **wow(margin_delta_pp=None)}, False),
    ]
    results = [{**_run_json(), "metrics": metrics} for metrics, _ in cases]
    assert _n8n(*results) == [exp for _, exp in cases]


@pytest.mark.skipif(NODE is None, reason="brak Node.js")
def test_n8n_text_says_nd_instead_of_null(tmp_path):
    m = transform_ecommerce(_load(tmp_path, CODEX_C)[0])
    (_flag, text), = _n8n_full(_run_json(m))
    assert "null" not in text and "margin n/d" in text and "(n/d)" in text


@pytest.mark.skipif(NODE is None, reason="brak Node.js")
def test_n8n_keeps_run_error_alerts():
    assert _n8n(_run_json(run_status="FAILED", error="AmbiguousImportError: plik odrzucony"),
                _run_json(data_status="BLOCKED_MISSING_SECRET")) == [True, True]


# ---------------------------------------------------------------------------
# C7 / obserwacje z plikow: pusty numer, brak statusu, tydzien bez przychodu
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("blank", [" ", ""])
def test_blank_order_id_cell_rejects_import(tmp_path, blank):
    rows = ["Z-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane",
            f"{blank};04.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane"]
    with pytest.raises(AmbiguousImportError, match="1 wierszy ma pusty numer zamówienia"):
        _load(tmp_path, rows)


@pytest.mark.parametrize("skipped", [
    ";;Razem;;;300,00 zł;;;;",                           # wiersz sumy: bez numeru i bez daty
    ";;;;;;;;;",                                         # pusty wiersz z samymi separatorami (eksport z Excela)
    " ;05.08.2026;Towar;Inne;1;;;;0%;Zrealizowane",      # bez numeru i bez przychodu
])
def test_blank_order_id_on_a_skipped_row_does_not_reject_import(tmp_path, skipped):
    # Zasada z dokumentacji: pusty numer odrzuca plik tylko wsrod wierszy przyjetych do importu.
    rows = ["Z-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane",
            "Z-2;04.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane", skipped]
    records, rep = _load(tmp_path, rows)
    assert [r["order_id"] for r in records] == ["Z-1", "Z-2"]
    assert any("pominięte" in w for w in rep.warnings), rep.warnings
    assert not any("nierozpoznanym statusem" in w for w in rep.warnings), rep.warnings


def test_blank_order_id_check_ignores_the_callers_index():
    import pandas as pd
    df = pd.DataFrame({"Nr zamówienia": ["Z-1", "Z-2", None],
                       "Data sprzedaży": ["2026-08-03", "2026-08-04", None],
                       "Wartość brutto": ["100", "100", "200"],
                       "Status zamówienia": ["Zrealizowane", "Zrealizowane", None]}, index=["x", "x", "x"])
    mapped, _ = map_dataframe(df)
    assert list(mapped["order_id"]) == ["Z-1", "Z-2"]


def test_missing_cost_warning_counts_only_rows_in_the_result(tmp_path):
    rows = ["Z-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane",
            "Z-2;03.08.2026;Towar;Inne;1;100,00 zł;;;0%;Anulowane",
            "Z-3;03.08.2026;Towar;Inne;1;100,00 zł;;;0%;Zwrot",
            "Z-4;03.08.2026;Towar;Inne;1;100,00 zł;;;0%;W kompletacji u kuriera",
            "Z-5;;Towar;Inne;1;100,00 zł;;;0%;Zrealizowane",            # pominiety: brak daty
            "Z-6;04.08.2026;Towar;Inne;1;;;;0%;Zrealizowane"]            # pominiety: brak przychodu
    records, rep = _load(tmp_path, rows)
    m = transform_ecommerce(records)
    assert m.profit_total == pytest.approx(20.0) and m.margin_pct == pytest.approx(20.0)
    assert not any("bez kosztu" in w for w in rep.warnings), rep.warnings


def test_mapper_result_statuses_match_the_transform():
    from app.sources.csv_mapper import RESULT_STATUSES
    from app.transforms.ecommerce_transform import REVENUE_STATUSES
    assert set(RESULT_STATUSES) == set(REVENUE_STATUSES)


def test_missing_cost_warning_names_only_result_rows(tmp_path):
    rows = ["Z-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane",
            "Z-2;03.08.2026;Towar;Inne;1;100,00 zł;;;0%;Oczekujące",
            "Z-3;03.08.2026;Towar;Inne;1;100,00 zł;;;0%;Anulowane"]
    records, rep = _load(tmp_path, rows)
    assert transform_ecommerce(records).profit_total is None
    cost_warnings = [w for w in rep.warnings if "bez kosztu" in w]
    assert len(cost_warnings) == 1 and cost_warnings[0].startswith("1 wierszy wyniku bez kosztu i zysku"), cost_warnings


def test_without_order_id_column_ids_are_still_generated(tmp_path):
    header = "Data sprzedaży;Wartość brutto;Koszt zakupu;Status zamówienia"
    records, rep = _load(tmp_path, ["03.08.2026;100,00 zł;80,00 zł;Zrealizowane",
                                    "04.08.2026;100,00 zł;80,00 zł;Zrealizowane"], header=header)
    assert [r["order_id"] for r in records] == ["ROW-00001", "ROW-00002"] and "order_id" in rep.generated


def test_missing_status_column_is_unreported_not_completed(tmp_path):
    header = "Nr zamówienia;Data sprzedaży;Wartość brutto;Koszt zakupu"
    rows = [f"S-{d};{d:02d}.08.2026;100,00 zł;80,00 zł" for d in range(3, 17)]
    m = transform_ecommerce(_load(tmp_path, rows, header=header)[0])
    assert m.revenue_total == pytest.approx(1400.0)
    assert m.revenue_unreported == pytest.approx(1400.0) and m.orders_unreported == 14
    assert m.revenue_completed == 0.0 and m.orders_completed == 0
    md = render_ecommerce_markdown(_payload(), m)
    assert "| w tym zrealizowane | 0,00 |" in md and "| w tym bez statusu (niepotwierdzone) | 1 400,00 |" in md
    assert "bez statusu w pliku 1 400,00" in template_narrative("ecommerce_demo", m)


def test_week_without_positive_revenue_has_no_margin_and_no_alert(tmp_path):
    rows = (_rows(_span(AUG3, AUG9), export=EXP_AUG)
            + _rows(_span(AUG10, AUG16), rev="0,00 zł", cost="0,00 zł", export=EXP_AUG))
    m, _, _ = _metrics(tmp_path, rows)
    weeks = {w["week"]: w for w in m.weekly}
    assert weeks["2026-W32"]["margin_pct"] == 20.0 and weeks["2026-W33"]["margin_pct"] is None
    assert weeks["2026-W33"]["profit"] == 0.0
    assert m.wow["margin_pct"] is None and m.wow["margin_delta_pp"] is None
    assert m.wow_basis == "non_positive_revenue"
    md = render_ecommerce_markdown(_payload(), m)
    assert "Marża spadła" not in md and "Przychód spadł" not in md and "-20" not in md.split("## Metryki")[0]
    if NODE:
        assert _n8n(_run_json(m)) == [False]


def test_polish_l_in_status_is_recognized(tmp_path):
    """„ł” ginęło w normalizacji: „Wysłane” i „Nieopłacone” trafiały do completed tylko przez wartość domyślną."""
    records, rep = _load(tmp_path, [
        "Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;60,00 zł;;0%;Wysłane",
        "Z-2;03.08.2026;Towar B;Inne;1;100,00 zł;60,00 zł;;0%;Nieopłacone",
    ])
    assert [r["status"] for r in records] == ["completed", "pending"]
    assert not any("nierozpoznanym statusem" in w for w in rep.warnings)


# ---------------------------------------------------------------------------
# Werdykt: oczekujace nie moga przykryc straty (kontrprzyklad z odbioru C7, 14.12.2026)
# ---------------------------------------------------------------------------
def test_pending_hides_healthy_margin_until_confirmed(tmp_path):
    loss = "Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;125,00 zł;;0%;Zrealizowane"
    big = "Z-2;04.08.2026;Towar B;Inne;1;900,00 zł;100,00 zł;;0%;{}"
    m = transform_ecommerce(_load(tmp_path, [loss, big.format("Oczekujące")])[0])
    md = render_ecommerce_markdown(_payload(), m)
    assert m.margin_pct == 77.5 and "MARŻA ZDROWA" not in md and "MARŻA WSTĘPNA (W TYM OCZEKUJĄCE)" in md
    done = transform_ecommerce(_load(tmp_path, [loss, big.format("Zrealizowane")])[0])
    assert "**MARŻA ZDROWA**" in render_ecommerce_markdown(_payload(), done)


def test_file_without_status_column_is_conditional(tmp_path):
    header = "Nr zamówienia;Data sprzedaży;Wartość brutto;Koszt zakupu"
    m = transform_ecommerce(_load(tmp_path, ["S-1;03.08.2026;100,00 zł;50,00 zł"], header=header)[0])
    assert "**WYNIK WARUNKOWY (brak potwierdzenia realizacji) — MARŻA ZDROWA**" in render_ecommerce_markdown(_payload(), m)


# ---------------------------------------------------------------------------
# Odbiór Codexa DAAS-PPC-17 (17.12.2026): fakty z pliku bez porad, których dane nie uzasadniają,
# liczby zamówień, które się sumują, polskie etykiety i jeden opis ograniczeń na stronę
# ---------------------------------------------------------------------------
def test_demo_distinguishes_observations_from_advice_and_scheduling():
    """Test z paczki odbiorczej Codexa (przeniesiony bez zmian w asercjach) + fakty, które zostają."""
    report = render_ecommerce_markdown(_payload(), _fixture_metrics())
    summary = template_narrative("ecommerce_demo", _fixture_metrics())
    assert "zrealizowane 12, oczekujące 1, zwroty 1, anulowane 1" in summary
    assert "2 zamówienia stratne" in summary and "2 zamówienia stratne" in report
    assert r"DEEP\_DISCOUNT" in report and "44,5 %" in report
    assert "199,00" in report and "Brak podstawy do wniosków i alertów" in report
    for claim in ("zjada marżę", "dywersyfikuj ofertę", "zabezpiecz dostawcę",
                  "najtańszy do naprawienia", "porówna się automatycznie", "poniedziałek 07:00"):
        assert claim not in report.casefold() and claim not in summary.casefold(), claim
    m = _fixture_metrics()
    assert all(" oraz marża " in a["note"] for a in m.anomalies if a["type"] == "DEEP_DISCOUNT")
    assert f"**{m.top_categories[0]['category']}** = 44,5 % przychodu w analizowanym pliku." in report
    assert "- Liczba zwrotów w pliku wynosi 1. Raport nie ustala ich przyczyn." in report
    assert "koncentracja ryzyka" not in report and "sprawdź opis/foto" not in report


def _count_row(md: str) -> tuple[list[str], list[int]]:
    row = next(line for line in md.splitlines() if line.startswith("| Zrealizowane / oczekujące"))
    label, value = [c.strip() for c in row.strip("|").split("|")]
    return label.split(" / "), [int(v) for v in value.split(" / ")]


@pytest.mark.parametrize("case", ["fixture", "unknown_status", "no_status_column"])
def test_order_count_row_adds_up_to_all_orders_in_polish(tmp_path, case):
    if case == "fixture":
        m = _fixture_metrics()
    elif case == "unknown_status":
        m = transform_ecommerce(_load(tmp_path, [
            "Z-1;03.08.2026;Towar A;Inne;1;100,00 zł;60,00 zł;;0%;Zrealizowane",
            "Z-2;03.08.2026;Towar B;Inne;1;500,00 zł;60,00 zł;;0%;W kompletacji u kuriera",
        ])[0])
    else:
        m = transform_ecommerce(_load(tmp_path, ["S-1;03.08.2026;100,00 zł;50,00 zł"],
                                      header="Nr zamówienia;Data sprzedaży;Wartość brutto;Koszt zakupu")[0])
    md = render_ecommerce_markdown(_payload(), m)
    assert "Completed / refunded / cancelled" not in md
    labels, counts = _count_row(md)
    assert labels[:4] == ["Zrealizowane", "oczekujące", "zwroty", "anulowane"]
    assert sum(counts) == m.orders_total
    if case == "fixture":
        assert counts == [12, 1, 1, 1]
    if case == "unknown_status":
        assert labels[4:] == ["nierozpoznany status"] and counts[4:] == [1]
    if case == "no_status_column":
        assert labels[4:] == ["bez statusu w pliku"] and counts[4:] == [1]


def test_week_coverage_is_polish_in_report_and_a_code_in_json(tmp_path):
    m = _fixture_metrics()
    assert {w["coverage"] for w in m.weekly} == {"unknown"}
    md = render_ecommerce_markdown(_payload(), m)
    weekly = md.split("## Tydzień do tygodnia")[1].split("## Top kategorie")[0]
    assert "| nieznane |" in weekly and "unknown" not in weekly
    confirmed = _fixture_metrics(export=(date(2026, 11, 2), date(2026, 11, 29)))
    labels = {w["coverage"] for w in confirmed.weekly}
    assert labels <= {"full", "partial"}
    weekly = render_ecommerce_markdown(_payload(), confirmed).split("## Tydzień do tygodnia")[1]
    assert "| pełne |" in weekly or "| częściowe |" in weekly
    assert "| full |" not in weekly and "| partial |" not in weekly
    for name, metrics, codes in (("unknown", m, {"unknown"}), ("confirmed", confirmed, {"full", "partial"})):
        written = ReportGenerator(tmp_path / name).write(
            "ecommerce_demo", "abcdef0123456789", DataStatus.LIVE_DATA, metrics, "test", metrics.orders_total,
            datetime(2026, 12, 12, 10, 0))
        weekly_json = json.loads(written.json.read_text(encoding="utf-8"))["metrics"]["weekly"]
        assert [w["coverage"] for w in weekly_json] == [w["coverage"] for w in metrics.weekly]
        assert {w["coverage"] for w in weekly_json} <= codes


def test_each_basis_note_appears_once_on_the_page():
    m = _fixture_metrics()
    notes = basis_notes(m)
    assert len(notes) >= 2
    payload = {**_payload(), "narrative": template_narrative("ecommerce_demo", m)}
    md = render_ecommerce_markdown(payload, m)
    for note in notes:
        assert md.count(md_text(note)) == 1, note
    assert "Podstawa wniosków" in payload["narrative"]          # streszczenie odsyła, nie powtarza


@pytest.mark.parametrize("n, phrase", [(1, "1 zamówienie stratne"), (2, "2 zamówienia stratne"),
                                       (4, "4 zamówienia stratne"), (5, "5 zamówień stratnych"),
                                       (12, "12 zamówień stratnych"), (22, "22 zamówienia stratne")])
def test_loss_order_count_uses_polish_plural(n, phrase):
    assert loss_orders_pl(n) == phrase


def test_records_without_origin_markers_recover_cost_or_profit():
    """Rekordy spoza mappera (fixture, Apify): pusty koszt przy podanym zysku nie jest kosztem 0."""
    base = {"date": "2026-08-03", "product": "T", "category": "Inne", "quantity": 1, "discount": 0.0,
            "status": "completed"}
    m = transform_ecommerce([{**base, "order_id": "A", "revenue": 100.0, "cost": None, "profit": 30.0},
                             {**base, "order_id": "B", "revenue": 100.0, "cost": 60.0, "profit": None}])
    assert m.cost_total == pytest.approx(130.0) and m.profit_total == pytest.approx(70.0)
    assert m.margin_pct == pytest.approx(35.0)
    assert m.rows_cost_derived_from_profit == 1 and m.rows_cost_missing == 0
    none = transform_ecommerce([{**base, "order_id": "C", "revenue": 100.0, "cost": None, "profit": None}])
    assert none.profit_total is None and none.rows_cost_missing == 1


# ---------------------------------------------------------------------------
# Recenzje Cursor Bugbot i Sourcery na PR #52 (17.12.2026): fakty bez porad także w gałęzi tydzień do tygodnia
# i w streszczeniu, powód każdego „n/d” w „Podstawie wniosków”, ostrzeżenia mappera tylko o wierszach importu
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("last_week, fact, advice", [
    ({"cost": "85,00 zł"}, "Marża spadła o 5,0 pp", ("rabat", "koszty zakupu")),
    ({"rev": "80,00 zł", "cost": "64,00 zł"}, "Przychód spadł o 20,0 %", ("reklamy", "konkurencję cenową")),
])
def test_verified_wow_drop_states_fact_without_advice(tmp_path, last_week, fact, advice):
    rows = _rows(_span(AUG3, AUG9), export=EXP_AUG) + _rows(_span(AUG10, AUG16), export=EXP_AUG, **last_week)
    m, _, _ = _metrics(tmp_path, rows)
    assert m.wow_basis == "ok"
    prak = render_ecommerce_markdown(_payload(), m).split("## PRAKTYCZNE WNIOSKI")[1]
    assert fact in prak and "bez wniosku o przyczynie" in prak
    for word in advice:
        assert word not in prak, word


@pytest.mark.parametrize("rows, header", [
    (_rows(_span(AUG3, AUG9)) + _rows(_span(AUG10, AUG16), cost="85,00 zł"), HEADER),   # zakres niepotwierdzony
    (_rows(_span(AUG3, AUG9), export=EXP_AUG), EXP_HEADER),                            # jeden tydzień
])
def test_summary_gives_no_week_over_week_advice_without_basis(tmp_path, rows, header):
    m, _, _ = _metrics(tmp_path, rows, header=header)
    assert m.wow_basis != "ok" and m.profit_total is not None and not m.loss_orders_count
    text = template_narrative("ecommerce_demo", m)
    assert "tydzień do tygodnia" not in text and "monitorować" not in text and "Rekomendacja" not in text
    assert "Ograniczenia wniosków opisuje sekcja „Podstawa wniosków”" in text


@pytest.mark.parametrize("rows", [
    ["S-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane",
     "K-1;04.08.2026;Towar;Inne;1;-150,00 zł;-120,00 zł;;0%;Zrealizowane"],   # korekta większa niż sprzedaż
    ["A-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Anulowane"],          # tylko anulowane: przychód 0
    ["R-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zwrot"],              # tylko zwroty: przychód 0
])
def test_undefined_margin_with_known_cost_is_explained(tmp_path, rows):
    m = transform_ecommerce(_load(tmp_path, rows)[0])
    assert m.profit_total is not None and m.margin_pct is None
    notes = [n for n in basis_notes(m) if n.startswith("Marża nieokreślona: przychód w wyniku")]
    assert len(notes) == 1, basis_notes(m)
    # zwroty i anulowane sa poza wynikiem: nota nie moze ich podawac jako przyczyny
    assert "zwrot" not in notes[0].casefold() and "anulow" not in notes[0].casefold(), notes[0]
    md = render_ecommerce_markdown({**_payload(), "narrative": template_narrative("ecommerce_demo", m)}, m)
    assert md.count(md_text(notes[0])) == 1


def test_single_week_states_why_there_is_no_comparison_once(tmp_path):
    m, _, _ = _metrics(tmp_path, _rows(_span(AUG3, AUG9), export=EXP_AUG))
    assert m.wow_basis == "no_comparison"
    notes = [n for n in basis_notes(m) if n.startswith("Brak podstawy do wniosków i alertów tydzień do tygodnia")]
    assert len(notes) == 1, basis_notes(m)
    md = render_ecommerce_markdown({**_payload(), "narrative": template_narrative("ecommerce_demo", m)}, m)
    assert md.count(md_text(notes[0])) == 1 and "Jeden tydzień w danych" not in md


def test_unknown_status_warning_counts_only_imported_rows(tmp_path):
    rows = ["Z-1;03.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;Zrealizowane",
            "Z-2;04.08.2026;Towar;Inne;1;100,00 zł;80,00 zł;;0%;W kompletacji u kuriera",
            ";;Razem;;;200,00 zł;;;;"]
    records, rep = _load(tmp_path, rows)
    assert transform_ecommerce(records).orders_unknown_status == 1
    assert [w for w in rep.warnings if "nierozpoznanym statusem" in w] == [
        "1 wierszy z nierozpoznanym statusem — poza wynikiem, pokazane osobno."]


def test_missing_status_column_warning_matches_the_report(tmp_path):
    records, rep = _load(tmp_path, ["Z-1;03.08.2026;Towar;100,00 zł;80,00 zł"],
                         header="Nr zamówienia;Data sprzedaży;Nazwa produktu;Wartość brutto;Koszt zakupu")
    status = [w for w in rep.warnings if "Brak kolumny statusu" in w]
    assert len(status) == 1 and "niepotwierdzone" in status[0], rep.warnings
    assert "przyjęto „zrealizowane”" not in status[0]
    assert not any("completed" in g for g in rep.generated), rep.generated
    assert transform_ecommerce(records).orders_completed == 0


def test_missing_cost_gives_only_the_profit_note(tmp_path):
    m = transform_ecommerce(_load(tmp_path, ["Z-1;03.08.2026;Towar;Inne;1;100,00 zł;;;0%;Zrealizowane"])[0])
    assert m.profit_total is None and m.margin_pct is None
    notes = basis_notes(m)
    assert sum(n.startswith("Zysk i marża nieokreślone") for n in notes) == 1, notes
    assert not any(n.startswith("Marża nieokreślona") for n in notes), notes


def test_practical_conclusions_name_orders_to_check_only_when_there_are_losses(tmp_path):
    clean, _, _ = _metrics(tmp_path, _rows(_span(AUG3, AUG9), export=EXP_AUG))
    assert basis_notes(clean) and not clean.loss_review
    prak = render_ecommerce_markdown(_payload(), clean).split("## PRAKTYCZNE WNIOSKI")[1]
    assert "- Ograniczenia wniosków: sekcja „Podstawa wniosków” wyżej." in prak
    assert "zamówienia do sprawdzenia" not in prak
    loss = transform_ecommerce(_load(tmp_path, ["Z-1;03.08.2026;Towar;Inne;1;100,00 zł;120,00 zł;;0%;Zrealizowane"])[0])
    assert loss.loss_review
    prak = render_ecommerce_markdown(_payload(), loss).split("## PRAKTYCZNE WNIOSKI")[1]
    assert "- Ograniczenia wniosków i zamówienia do sprawdzenia: sekcja „Podstawa wniosków” wyżej." in prak


def test_weekly_margin_without_value_is_explained_under_the_table(tmp_path):
    rows = (["K-1;05.08.2026;Towar;Inne;1;-300,00 zł;-240,00 zł;;0%;Zrealizowane"]
            + _rows(_span(AUG10, AUG16)))
    m = transform_ecommerce(_load(tmp_path, rows)[0])
    assert any(w["margin_pct"] is None for w in m.weekly) and m.margin_pct is not None
    weekly = render_ecommerce_markdown(_payload(), m).split("## Tydzień do tygodnia")[1].split("## Top kategorie")[0]
    assert "_n/d — tydzień bez dodatniego przychodu" in weekly
    full = transform_ecommerce(_load(tmp_path, _rows(_span(AUG3, AUG9)) + _rows(_span(AUG10, AUG16)))[0])
    assert all(w["margin_pct"] is not None for w in full.weekly)
    assert "_n/d — tydzień" not in render_ecommerce_markdown(_payload(), full)


def test_skipped_row_is_named_skipped_in_the_export_range_warning(tmp_path):
    rows = _rows(_span(AUG3, AUG9), export=EXP_AUG) + [";;Razem;;;700,00 zł;;;;;" + ";".join(EXP_AUG)]
    _, rep = _load(tmp_path, rows, header=EXP_HEADER)
    rng = [w for w in rep.warnings if w.startswith("Zakres eksportu niepotwierdzony")]
    assert len(rng) == 1 and "pominiętych" in rng[0] and "odrzuconych" not in rng[0], rep.warnings
