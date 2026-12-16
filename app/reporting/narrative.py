"""Streszczenie wykonawcze (executive summary) raportu.

Zasada: LLM NIGDY nie liczy. Dostaje gotowe metryki z DuckDB/pandas i tylko je opisuje.

LLM jest OPT-IN: wywolanie zewnetrznego API nastepuje wylacznie, gdy wywolujacy poda `api_key`,
a runner robi to tylko przy DAAS_LLM_NARRATIVE=true (`Settings.llm_api_key`). Sam ANTHROPIC_API_KEY
w srodowisku niczego nie wysyla. Do dostawcy trafiaja wylacznie zagregowane metryki — bez order_id,
nazw produktow, nazwy klienta i nazwy hosta. Brak klucza albo blad sieci -> deterministyczny szablon.

narrative_source: "LLM" | "TEMPLATE"
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx

from app.core.models import CS2Metrics, EcommerceMetrics, UkscMetrics
from app.reporting.fmt import pln
from app.reporting.i18n import messages

log = logging.getLogger(__name__)

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = os.getenv("NARRATIVE_MODEL", "claude-sonnet-4-5")

#: Prompt PL zostaje stala (dotychczasowy tekst). EN jest w katalogu `llm_system`.
SYSTEM_PROMPT = messages("pl")("llm_system")


#: Adnotacja w raporcie, gdy streszczenie pochodzi od modelu (PL; UKSC cytuje te stala).
LLM_ANNOTATION = messages("pl")("llm_annotation")

#: Klucze, ktore nigdy nie opuszczaja serwera w payloadzie do LLM (identyfikatory i dane osobowe/handlowe).
_NEVER_SEND = frozenset({"order_id", "product", "client_name", "host", "package_sha256"})


def source_label(source: str | None, language: str = "pl") -> str:
    """Etykieta zrodla streszczenia do raportu (Markdown/HTML)."""
    msg = messages(language)
    if source == "LLM":
        return f"{msg('llm_annotation')} (LLM)"
    return msg("template_annotation")


def build_narrative(pipeline: str, metrics: Any, client_name: str | None = None, *,
                    api_key: str | None = None, language: str = "pl") -> tuple[str, str]:
    """Zwraca (tekst, źródło) gdzie źródło ∈ {"LLM", "TEMPLATE"}.

    `api_key=None` (domyslnie) oznacza szablon i brak jakiegokolwiek ruchu sieciowego.
    `language` wybiera katalog (`pl` domyslnie, `en` po angielsku).
    """
    if api_key:
        try:
            return _llm_narrative(api_key, pipeline, metrics, language), "LLM"
        except Exception as exc:  # noqa: BLE001
            log.warning("LLM narrative failed (%s: %s) -> template", type(exc).__name__, exc)
    return template_narrative(pipeline, metrics, client_name, language=language), "TEMPLATE"


# ----------------------------------------------------------------------
def _strip(node: Any) -> Any:
    """Rekurencyjnie usuwa klucze z `_NEVER_SEND`."""
    if isinstance(node, dict):
        return {k: _strip(v) for k, v in node.items() if k not in _NEVER_SEND}
    if isinstance(node, list):
        return [_strip(v) for v in node]
    return node


def _compact(metrics: Any) -> dict[str, Any]:
    d = metrics.model_dump() if hasattr(metrics, "model_dump") else dict(metrics)
    out = {k: v for k, v in d.items() if not isinstance(v, (list, dict))}
    # kilka list w skrócie, żeby LLM miał kontekst bez zalewu
    for key in ("top_categories", "loss_orders", "map_breakdown"):
        if isinstance(d.get(key), list):
            out[key] = d[key][:3]
    if isinstance(d.get("wow"), dict):
        out["week_over_week"] = d["wow"]
    return _strip(out)


def _llm_narrative(api_key: str, pipeline: str, metrics: Any, language: str = "pl") -> str:
    payload = {
        "model": DEFAULT_MODEL,
        "max_tokens": 400,
        "system": messages(language)("llm_system"),
        "messages": [{
            "role": "user",
            "content": f"pipeline: {pipeline}\n\nJSON:\n"
                       + json.dumps(_compact(metrics), ensure_ascii=False, default=str),
        }],
    }
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    r = httpx.post(ANTHROPIC_URL, headers=headers, json=payload, timeout=30.0)
    r.raise_for_status()
    text = "".join(block.get("text", "") for block in r.json().get("content", []) if block.get("type") == "text")
    if not text.strip():
        raise ValueError("empty LLM response")
    return text.strip()


# ----------------------------------------------------------------------
def _pln(x: float) -> str:
    return pln(x)


def template_narrative(pipeline: str, metrics: Any, client_name: str | None = None, *,
                       language: str = "pl") -> str:
    msg = messages(language)
    if isinstance(metrics, CS2Metrics):
        return _cs2_narrative(metrics, msg)
    if isinstance(metrics, EcommerceMetrics):
        return _ecommerce_narrative(metrics, client_name, msg)
    if isinstance(metrics, UkscMetrics):
        return _uksc_narrative(metrics, msg)
    return msg("nar_unknown")


def _cs2_narrative(m: CS2Metrics, msg: Any) -> str:
    if m.matches == 0:
        return msg("nar_cs2_empty")
    trend = {"UP": msg("trend_up"), "DOWN": msg("trend_down"), "FLAT": msg("trend_flat")}[m.form_trend]
    s = msg("nar_cs2_open", matches=m.matches, wins=m.wins, losses=m.losses, ties=m.ties,
            win_rate=m.win_rate, kd=m.kd_ratio, rating=m.avg_rating, adr=m.avg_adr, hs=m.hs_pct,
            form=m.form_score, trend=trend)
    if m.best_map and m.worst_map and m.best_map != m.worst_map:
        s += msg("nar_cs2_maps", best=m.best_map, worst=m.worst_map)
    ban = ""
    if m.worst_map and m.worst_map != m.best_map:
        ban = msg("nar_cs2_ban", map=m.worst_map)
    rec = msg("nar_cs2_keep") if m.form_trend != "DOWN" else msg("nar_cs2_train")
    return s + msg("nar_cs2_rec", rec=rec, ban=ban)


def _ecommerce_narrative(m: EcommerceMetrics, client_name: str | None, msg: Any) -> str:
    if m.orders_total == 0:
        return msg("nar_ecom_empty")
    who = msg("nar_ecom_who", name=client_name) if client_name else ""
    aov = msg.missing() if m.avg_order_value is None else msg.money(m.avg_order_value)
    s = msg("nar_ecom_open", who=who, orders=m.orders_total, completed=m.orders_completed,
            refunded=m.orders_refunded, cancelled=m.orders_cancelled, revenue=msg.money(m.revenue_total),
            cost=msg.money(m.cost_total), profit=msg.money(m.profit_total), margin=msg.pct(m.margin_pct, 2),
            aov=aov, discount=msg.pct(m.avg_discount_pct, 2))
    if m.loss_orders_count:
        s += msg("nar_ecom_loss", n=m.loss_orders_count, total=msg.money(m.loss_orders_total))
    if m.wow:
        w = m.wow
        dr = w["revenue_delta_pct"]
        if (dr or 0) > 0:
            direction = msg("nar_up")
        elif (dr or 0) < 0:
            direction = msg("nar_down")
        else:
            direction = msg("nar_flat")
        # `if dr` jak dotychczas: 0 i None nie dopisuja "o N %".
        delta = msg("nar_by", amount=msg.pct(abs(dr))) if dr else ""
        partial = msg("nar_partial_week") if w.get("partial_week") else ""
        s += msg("nar_ecom_wow", week=w["week"], prev=w["prev_week"], direction=direction, delta=delta,
                 margin_prev=msg.pct(w["margin_prev"]), margin=msg.pct(w["margin_pct"]), partial=partial)
    if m.top_categories:
        top = m.top_categories[0]
        s += msg("nar_ecom_top", category=top["category"], share=msg.pct(top["revenue_share_pct"]),
                 margin=msg.pct(top["margin_pct"]))
    rec = msg("nar_ecom_rec_loss") if m.loss_orders_count else msg("nar_ecom_rec_ok")
    return s + msg("nar_ecom_rec", rec=rec)


def _uksc_narrative(m: UkscMetrics, msg: Any) -> str:
    documented = m.passed + m.failed + m.warned
    s = msg("nar_uksc_open", host=m.host, checks=m.checks_total, documented=documented,
            coverage=m.coverage_pct, manual=m.manual)
    if m.na_no_admin:
        s += msg("nar_uksc_no_admin", n=m.na_no_admin)
    s += msg("nar_uksc_result", passed=m.passed, failed=m.failed, warned=m.warned, pass_pct=m.pass_pct)
    if m.failed_controls:
        ids = ", ".join(str(c["control_id"]) for c in m.failed_controls[:5])
        s += msg("nar_uksc_fix", ids=ids)
    if m.diff_vs_previous:
        d = m.diff_vs_previous
        s += msg("nar_uksc_diff", improved=len(d["improved"]), regressed=len(d["regressed"]))
    return s + msg("nar_uksc_close")
