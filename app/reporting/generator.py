"""Generator raportów JSON + Markdown do runtime/reports/."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.models import CS2Metrics, DataStatus, EcommerceMetrics, UkscMetrics
from app.reporting.fmt import pln, sanitize_floats
from app.reporting.html import render_html
from app.reporting.i18n import ReportText, messages
from app.reporting.narrative import build_narrative, source_label
from app.reporting.safe import md_text

#: Jezyk raportu. `pl` (domyslne locale organizacji) zostawia dotychczasowe zdania.
#: `en` bierze ten sam katalog (`app.reporting.i18n`). UKSC ma wlasny raport PL w `uksc_report.py`.
DEFAULT_LANGUAGE = "pl"

#: Tytul raportu wg pipeline'u i jezyka. Brak jezyka -> EN; brak pipeline'u -> `Report <pipeline>`.
_TITLES: dict[str, dict[str, str]] = {
    "cs2_demo": {"pl": "Raport statystyk CS2", "en": "CS2 Performance Report"},
    "ecommerce_demo": {"pl": "Raport sprzedaży e-commerce B2B", "en": "E-Commerce B2B Sales Report"},
}

def report_title(pipeline: str, language: str = DEFAULT_LANGUAGE) -> str:
    """Tytul raportu dla pipeline'u w danym jezyku (ten sam w naglowku Markdown i w <title> HTML)."""
    by_lang = _TITLES.get(pipeline, {})
    return by_lang.get(language) or by_lang.get("en") or f"Report {pipeline}"


def _headers_for(cols: list[str], language: str) -> list[str]:
    """Etykiety naglowkow. Klucz bez wpisu w katalogu zostaje (szukamy wiersza po kluczu, nie po etykiecie)."""
    return messages(language).headers(cols)


@dataclass
class ReportPaths:
    md: Path
    json: Path
    html: Path
    narrative: str
    narrative_source: str


class ReportGenerator:
    def __init__(self, reports_dir: Path, llm_api_key: str | None = None):
        """`llm_api_key` ustawiony tylko przy DAAS_LLM_NARRATIVE=true; None = zawsze szablon, zero ruchu do dostawcy."""
        self.reports_dir = Path(reports_dir)
        self.llm_api_key = llm_api_key
        self.reports_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    def write(self, pipeline: str, run_id: str, data_status: DataStatus, metrics: Any,
              source_detail: str, records: int, started_at: datetime,
              client_name: str | None = None, language: str = DEFAULT_LANGUAGE) -> ReportPaths:
        stamp = started_at.strftime("%Y%m%d_%H%M%S")
        base = f"{pipeline}_{stamp}_{run_id[:8]}"
        json_path = self.reports_dir / f"{base}.json"
        md_path = self.reports_dir / f"{base}.md"
        html_path = self.reports_dir / f"{base}.html"

        language = messages(language).language
        # Raport UKSC jest zapisem ustawowym po polsku (naglowki, etykiety kontroli).
        # Jezyk organizacji nie miesza angielskiego streszczenia i chromu HTML z polskim cialem.
        if isinstance(metrics, UkscMetrics):
            language = "pl"
        narrative, narrative_source = build_narrative(
            pipeline, metrics, client_name, api_key=self.llm_api_key, language=language)

        payload = {
            "run_id": run_id,
            "pipeline": pipeline,
            "client_name": client_name,
            "data_status": data_status.value,
            "source_detail": source_detail,
            "records_processed": records,
            "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
            "narrative": narrative,
            "narrative_source": narrative_source,
            "metrics": sanitize_floats(metrics.model_dump() if hasattr(metrics, "model_dump") else metrics),
        }
        # allow_nan=False: gdyby NaN/inf przeszedl sanityzacje, zapis zawiedzie glosno zamiast wyprodukowac niepoprawny JSON
        json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str, allow_nan=False),
                             encoding="utf-8")

        if isinstance(metrics, CS2Metrics):
            md = render_cs2_markdown(payload, metrics, language=language)
            title = report_title("cs2_demo", language)
        elif isinstance(metrics, EcommerceMetrics):
            md = render_ecommerce_markdown(payload, metrics, language=language)
            title = report_title("ecommerce_demo", language)
        elif isinstance(metrics, UkscMetrics):
            from app.reporting.uksc_report import render_uksc_markdown
            md = render_uksc_markdown(payload, metrics)
            title = "Raport statusu UKSC — artefakty techniczne stacji"
        else:
            dump = json.dumps(payload, indent=2, default=str, allow_nan=False).replace("```", "'" * 3)
            md = f"# Report {pipeline}\n\n```json\n{dump}\n```\n"
            title = f"Report {pipeline}"
        md_path.write_text(md, encoding="utf-8")

        # w HTML streszczenie idzie do osobnego boxu — usuwamy blockquote z MD, żeby nie dublować
        md_for_html = re.sub(r"^> .*(?:\n>.*)*\n\n", "", md, count=1, flags=re.MULTILINE)
        html_doc = render_html(md_for_html, title=title, data_status=data_status.value, narrative=narrative,
                               narrative_source=narrative_source, client_name=client_name, language=language)
        html_path.write_text(html_doc, encoding="utf-8")

        # zawsze aktualny "latest" per pipeline (wygodne dla n8n / dashboardów / linku dla klienta)
        for src, ext in ((json_path, "json"), (md_path, "md"), (html_path, "html")):
            (self.reports_dir / f"{pipeline}_latest.{ext}").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        return ReportPaths(md=md_path, json=json_path, html=html_path,
                           narrative=narrative, narrative_source=narrative_source)


# ----------------------------------------------------------------------
def _header(payload: dict[str, Any], title: str, msg: ReportText) -> str:
    badge = {"LIVE_DATA": "🟢 LIVE_DATA", "MOCK_DATA": "🟡 MOCK_DATA", "BLOCKED_MISSING_SECRET": "🔴 BLOCKED"}
    client = ""
    if payload.get("client_name"):
        client = f"| {msg('field_client')} | {md_text(payload['client_name'])} |\n"
    return (
        f"# {title}\n\n"
        f"| {msg('field_field')} | {msg('field_value')} |\n|---|---|\n"
        f"{client}"
        f"| run_id | `{payload['run_id']}` |\n"
        f"| pipeline | `{payload['pipeline']}` |\n"
        f"| {msg('field_source')} | {badge.get(payload['data_status'], payload['data_status'])} |\n"
        f"| {msg('field_source_detail')} | {md_text(payload['source_detail'])} |\n"
        f"| {msg('field_records')} | {payload['records_processed']} |\n"
        f"| {msg('field_generated')} | {payload['generated_at']} |\n\n"
    )


def _pln(x: float | int | None) -> str:
    """Format PL: 7 255,95 (spacja tysięcy, przecinek dziesiętny). Patrz `app.reporting.fmt.pln`."""
    return pln(x)


def _delta(value: float | None, unit: str, msg: ReportText) -> str:
    if value is None:
        return msg.missing()
    arrow = "▲" if value > 0 else "▼" if value < 0 else "="
    shown = msg.pp(value) if unit.strip() == "pp" else msg.pct(value, 1, signed=True)
    return f"{arrow} {shown}"


def _money_formats(msg: ReportText) -> dict[str, Callable[[Any], str]]:
    return {"revenue": msg.money, "cost": msg.money, "profit": msg.money, "aov": msg.money}


def _pct1(msg: ReportText) -> Callable[[Any], str]:
    return lambda value: msg.pct(value, 1)


def _discount(msg: ReportText) -> Callable[[Any], str]:
    """Rabat w danych zamowien to ulamek 0-1 (0,3 = 30 %)."""
    return lambda value: msg.pct(None if value is None else 100 * float(value), 0)


def _table(rows: list[dict[str, Any]], cols: list[str], msg: ReportText,
           formats: dict[str, Callable[[Any], str]] | None = None,
           headers: list[str] | None = None) -> str:
    if not rows:
        return msg("no_data") + "\n"
    fmt = formats or {}
    labels = headers or cols

    def cell(row: dict[str, Any], col: str) -> str:
        value = row.get(col, "")
        if col in fmt:
            return fmt[col](value)
        shown = msg.cell(col, value)
        return md_text(value if shown is None else shown)

    # etykiety naglowkow sa kontrolowane przez katalog, nie pochodza od klienta
    head = "| " + " | ".join(labels) + " |\n|" + "---|" * len(cols) + "\n"
    body = "".join("| " + " | ".join(cell(r, c) for c in cols) + " |\n" for r in rows)
    return head + body


def _quote(payload: dict[str, Any], msg: ReportText) -> str:
    if not payload.get("narrative"):
        return ""
    return (f"> {md_text(payload['narrative'])}\n>\n"
            f"> _{source_label(payload.get('narrative_source'), msg.language)}_\n\n")


def _metric_table(rows: list[dict[str, Any]], msg: ReportText) -> str:
    return _table(rows, ["metryka", "wartość"], msg, headers=msg.headers(["metryka", "wartość"]))


def render_cs2_markdown(payload: dict[str, Any], m: CS2Metrics, language: str = DEFAULT_LANGUAGE) -> str:
    msg = messages(language)
    if m.form_score >= 65:
        verdict = msg("verdict_form_high")
    elif m.form_score >= 45:
        verdict = msg("verdict_form_stable")
    else:
        verdict = msg("verdict_form_low")
    s = _header(payload, report_title("cs2_demo", msg.language), msg)
    s += f"## {msg('section_verdict')}\n\n"
    s += msg("cs2_verdict", verdict=verdict, score=m.form_score, trend=m.form_trend,
             win_rate=m.win_rate, matches=m.matches, kd=m.kd_ratio, rating=m.avg_rating)
    s += _quote(payload, msg)
    s += f"## {msg('section_metrics')}\n\n"
    s += _metric_table([
        {"metryka": msg("m_matches"), "wartość": f"{m.matches} ({m.wins}/{m.losses}/{m.ties})"},
        {"metryka": msg("m_win_rate"), "wartość": f"{m.win_rate}%"},
        {"metryka": msg("m_kd"), "wartość": f"{m.kd_ratio} ({m.kills}/{m.deaths})"},
        {"metryka": msg("m_assists"), "wartość": m.assists},
        {"metryka": msg("m_avg_rating"), "wartość": m.avg_rating},
        {"metryka": msg("m_avg_adr"), "wartość": m.avg_adr},
        {"metryka": msg("m_hs"), "wartość": f"{m.hs_pct}%"},
        {"metryka": msg("m_form"), "wartość": f"{m.form_score}/100 ({m.form_trend})"},
        {"metryka": msg("m_maps"), "wartość": f"{md_text(m.best_map)} / {md_text(m.worst_map)}"},
    ], msg)
    map_cols = ["map", "matches", "win_rate", "avg_rating", "avg_adr", "kd"]
    s += f"\n## {msg('section_maps')}\n\n" + _table(
        m.map_breakdown, map_cols, msg, headers=msg.headers(map_cols))
    last5_cols = ["played_at", "map", "opponent", "result", "score_team", "score_opponent", "kills", "deaths",
                  "rating", "adr"]
    s += f"\n## {msg('section_last5')}\n\n" + _table(
        m.last5, last5_cols, msg, headers=msg.headers(last5_cols))
    s += f"\n## {msg('section_actions')}\n\n"
    if m.worst_map and m.best_map and m.worst_map != m.best_map:
        s += msg("act_train_map", worst=md_text(m.worst_map), best=md_text(m.best_map))
    if m.form_trend == "DOWN":
        s += msg("act_trend_down")
    elif m.form_trend == "UP":
        s += msg("act_trend_up")
    if m.hs_pct < 45:
        s += msg("act_hs", hs=m.hs_pct)
    s += msg("act_cs2_next")
    return s


def render_ecommerce_markdown(payload: dict[str, Any], m: EcommerceMetrics,
                              language: str = DEFAULT_LANGUAGE) -> str:
    msg = messages(language)
    if m.margin_pct is None:
        verdict = msg("verdict_margin_unknown")
    elif m.margin_pct >= 25:
        verdict = msg("verdict_margin_healthy")
    elif m.margin_pct >= 10:
        verdict = msg("verdict_margin_pressure")
    else:
        verdict = msg("verdict_margin_critical")
    s = _header(payload, report_title("ecommerce_demo", msg.language), msg)
    s += f"## {msg('section_verdict')}\n\n"
    s += msg("ecom_verdict", verdict=verdict, margin=msg.pct(m.margin_pct, 2),
             revenue=msg.money(m.revenue_total), profit=msg.money(m.profit_total),
             loss_n=m.loss_orders_count, loss=msg.money(m.loss_orders_total))
    if m.wow:
        w = m.wow
        partial = msg("partial_week") if w.get("partial_week") else ""
        s += msg("ecom_wow", week=w["week"], prev=w["prev_week"],
                 rev_delta=_delta(w["revenue_delta_pct"], "%", msg),
                 rev=msg.money(w["revenue"]), rev_prev=msg.money(w["revenue_prev"]),
                 profit_delta=_delta(w["profit_delta_pct"], "%", msg),
                 margin_delta=_delta(w["margin_delta_pp"], " pp", msg),
                 margin=msg.pct(w["margin_pct"]), margin_prev=msg.pct(w["margin_prev"]),
                 orders=w["orders"], orders_prev=w["orders_prev"], partial=partial)
    s += _quote(payload, msg)
    s += f"## {msg('section_metrics')}\n\n"
    aov = msg.missing() if m.avg_order_value is None else msg.money(m.avg_order_value)
    money = _money_formats(msg)
    pct1 = _pct1(msg)
    s += _metric_table([
        {"metryka": msg("m_orders"), "wartość": m.orders_total},
        {"metryka": msg("m_status"),
         "wartość": f"{m.orders_completed} / {m.orders_refunded} / {m.orders_cancelled}"},
        {"metryka": msg("m_revenue"), "wartość": msg.money(m.revenue_total)},
        {"metryka": msg("m_cost"), "wartość": msg.money(m.cost_total)},
        {"metryka": msg("m_profit"), "wartość": msg.money(m.profit_total)},
        {"metryka": msg("m_margin"), "wartość": msg.pct(m.margin_pct, 2)},
        {"metryka": msg("m_aov"), "wartość": aov},
        {"metryka": msg("m_discount"), "wartość": msg.pct(m.avg_discount_pct, 2)},
    ], msg)
    if m.weekly:
        weekly_cols = ["week", "week_start", "days", "orders", "revenue", "profit", "margin_pct", "aov"]
        s += f"\n## {msg('section_wow')}\n\n" + _table(
            m.weekly, weekly_cols, msg, {**money, "margin_pct": pct1}, headers=msg.headers(weekly_cols))
        if not m.wow:
            s += "\n" + msg("one_week") + "\n"
    cat_cols = ["category", "orders", "revenue", "profit", "margin_pct", "revenue_share_pct"]
    s += f"\n## {msg('section_categories')}\n\n" + _table(
        m.top_categories, cat_cols, msg,
        {**money, "margin_pct": pct1, "revenue_share_pct": pct1}, headers=msg.headers(cat_cols))
    if any(c.get("margin_pct") is None for c in m.top_categories):
        s += "\n" + msg("no_revenue_category") + "\n"
    prod_cols = ["product", "orders", "units", "revenue", "profit"]
    s += f"\n## {msg('section_products')}\n\n" + _table(
        m.top_products, prod_cols, msg, money, headers=msg.headers(prod_cols))
    loss_cols = ["order_id", "date", "product", "category", "revenue", "cost", "profit", "discount"]
    s += f"\n## {msg('section_losses')}\n\n" + _table(
        m.loss_orders, loss_cols, msg, {**money, "discount": _discount(msg)}, headers=msg.headers(loss_cols))
    anomaly_cols = ["order_id", "type", "product", "revenue", "profit", "discount_pct", "note"]
    s += f"\n## {msg('section_anomalies')}\n\n" + _table(
        m.anomalies, anomaly_cols, msg, {**money, "discount_pct": pct1}, headers=msg.headers(anomaly_cols))
    s += f"\n## {msg('section_actions')}\n\n"
    if m.wow:
        w = m.wow
        if w["revenue_delta_pct"] is not None and w["revenue_delta_pct"] <= -15 and not w.get("partial_week"):
            s += msg("act_revenue_drop", delta=msg.pct(abs(w["revenue_delta_pct"])),
                     prev=msg.money(w["revenue_prev"]), cur=msg.money(w["revenue"]))
        if w["margin_delta_pp"] <= -3:
            s += msg("act_margin_drop", delta=msg.pp_abs(w["margin_delta_pp"]),
                     prev=msg.pct(w["margin_prev"]), cur=msg.pct(w["margin_pct"]))
        elif w["margin_delta_pp"] >= 3:
            s += msg("act_margin_rise", delta=msg.pp_abs(w["margin_delta_pp"]),
                     prev=msg.pct(w["margin_prev"]), cur=msg.pct(w["margin_pct"]))
    if m.loss_orders_count:
        worst = m.loss_orders[0]
        s += msg("act_block_discount", product=md_text(worst["product"]))
        s += msg("act_margin_floor", n=m.loss_orders_count)
    if m.top_categories:
        top = m.top_categories[0]
        s += msg("act_concentration", category=md_text(top["category"]),
                 share=msg.pct(top["revenue_share_pct"]))
    if m.orders_refunded:
        s += msg("act_refunds", n=m.orders_refunded)
    s += msg("act_next_run")
    return s
