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
from app.reporting.fmt import loss_orders_pl, pct, pln

log = logging.getLogger(__name__)

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = os.getenv("NARRATIVE_MODEL", "claude-sonnet-4-5")

SYSTEM_PROMPT = (
    "Jesteś analitykiem biznesowym. Dostajesz JSON z policzonymi metrykami. "
    "Napisz streszczenie wykonawcze po polsku: 3-5 zdań, rzeczowo, bez marketingu, bez nagłówków. "
    "ZASADA BEZWZGLĘDNA: każda liczba w tekście musi pochodzić wprost z JSON — nie licz nic sam, "
    "nie zaokrąglaj inaczej niż w danych, nie wymyślaj wartości. Jeśli czegoś nie ma w JSON, nie wspominaj o tym. "
    "Zakończ jednym zdaniem z najważniejszą rekomendacją. "
    "Jeśli pole wow_basis ma wartość inną niż \"ok\", nie formułuj wniosków tydzień do tygodnia — napisz, "
    "że brak do nich podstawy. Jeśli profit_total albo margin_pct ma wartość null, nie oceniaj zysku ani marży "
    "i napisz, że są nieokreślone z powodu brakujących kosztów. Nie formułuj nakazów dotyczących rabatów: "
    "zamówienia stratne opisz jako do sprawdzenia, bez wniosku o przyczynie."
)


#: Adnotacja w raporcie, gdy streszczenie pochodzi od modelu.
LLM_ANNOTATION = "streszczenie wygenerowane przez model"

#: Klucze, ktore nigdy nie opuszczaja serwera w payloadzie do LLM (identyfikatory i dane osobowe/handlowe).
_NEVER_SEND = frozenset({"order_id", "product", "client_name", "host", "package_sha256"})


def basis_notes(m: EcommerceMetrics) -> list[str]:
    """Powody wstrzymania wnioskow (PL), te same w JSON (`basis_notes`) i w sekcji \"Podstawa wnioskow\" (Markdown,
    HTML). Streszczenie szablonowe do nich odsyla zamiast powtarzac je slowo w slowo.

    Kazde "n/d" zysku albo marzy calego wyniku i brak porownania tydzien do tygodnia ma tu swoj powod; "n/d" w tabelach
    tygodni i kategorii objasniaja przypisy pod tymi tabelami. Pusta lista = raport ma podstawe do porownan, ktore
    pokazuje. Porady o rabatach raport nie formuluje nigdy."""
    notes: list[str] = []
    if m.profit_total is None:
        notes.append(f"Zysk i marża nieokreślone: {m.rows_cost_missing} wierszy wyniku bez kosztu i zysku "
                     "(brak danych, nie zero) — uzupełnij koszty w eksporcie.")
    elif m.margin_pct is None:
        notes.append(f"Marża nieokreślona: przychód w wyniku {pln(m.revenue_total)} nie jest dodatni (w wyniku nie "
                     "ma sprzedaży albo korekty z ujemnym przychodem ją znoszą), więc marży nie da się policzyć.")
    if m.loss_review:
        r = m.loss_review
        notes.append(f"Do sprawdzenia: {loss_orders_pl(r['known_loss_orders'])} z ustalonym kosztem, łącznie "
                     f"{pln(r['known_loss_total'])}; z rabatem > {r['discount_threshold_pct']}%: "
                     f"{r['deep_discount_loss_orders']} ({pln(r['deep_discount_loss_total'])}). Współwystępowanie "
                     "straty i rabatu nie dowodzi przyczyny — raport nie formułuje porady o rabatach.")
    wow = {
        "no_comparison": "w wyniku jest mniej niż dwa tygodnie z zamówieniami, więc nie ma czego porównać",
        "export_coverage_unconfirmed": "zakres eksportu nie został osobno potwierdzony (filtr okresu runu tego "
                                       "nie zastępuje), więc skrajne tygodnie mogą być niepełne",
        "weeks_not_adjacent": "porównywane tygodnie nie sąsiadują ze sobą",
        "non_positive_revenue": "w porównywanym tygodniu przychód nie jest dodatni, więc marża jest nieokreślona",
        "partial_week": "porównywane tygodnie nie są w całości objęte potwierdzonym zakresem eksportu",
        "last_week_not_range_end": "po ostatnim porównywanym tygodniu zakres eksportu trwa dalej (np. tydzień bez "
                                   "sprzedaży na końcu), więc nie jest to ostatni tydzień zakresu",
        "unverified_data": "w porównywanych tygodniach są zamówienia oczekujące, wiersze bez kosztu albo "
                           "ze statusem nieustalonym lub dopełnionym",
    }.get(m.wow_basis)
    if wow:
        notes.append(f"Brak podstawy do wniosków i alertów tydzień do tygodnia: {wow}.")
    if m.orders_unknown_status:
        notes.append(f"{m.orders_unknown_status} wierszy z nierozpoznanym statusem "
                     f"({pln(m.revenue_unknown_status)}) jest poza wynikiem.")
    return notes


def source_label(source: str | None) -> str:
    """Etykieta zrodla streszczenia do raportu (Markdown/HTML)."""
    if source == "LLM":
        return f"{LLM_ANNOTATION} (LLM)"
    return "streszczenie: TEMPLATE"


def build_narrative(pipeline: str, metrics: Any, client_name: str | None = None, *,
                    api_key: str | None = None) -> tuple[str, str]:
    """Zwraca (tekst, źródło) gdzie źródło ∈ {"LLM", "TEMPLATE"}.

    `api_key=None` (domyslnie) oznacza szablon i brak jakiegokolwiek ruchu sieciowego.
    """
    if api_key:
        try:
            return _llm_narrative(api_key, pipeline, metrics), "LLM"
        except Exception as exc:  # noqa: BLE001
            log.warning("LLM narrative failed (%s: %s) -> template", type(exc).__name__, exc)
    return template_narrative(pipeline, metrics, client_name), "TEMPLATE"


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


def _llm_narrative(api_key: str, pipeline: str, metrics: Any) -> str:
    payload = {
        "model": DEFAULT_MODEL,
        "max_tokens": 400,
        "system": SYSTEM_PROMPT,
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


def template_narrative(pipeline: str, metrics: Any, client_name: str | None = None) -> str:
    who = f" dla {client_name}" if client_name else ""
    if isinstance(metrics, CS2Metrics):
        m = metrics
        if m.matches == 0:
            return "Brak meczów w analizowanym oknie — streszczenie niedostępne."
        trend = {"UP": "rośnie", "DOWN": "spada", "FLAT": "jest stabilny"}[m.form_trend]
        s = (f"W analizowanym oknie rozegrano {m.matches} meczów (bilans {m.wins}-{m.losses}-{m.ties}, "
             f"win rate {m.win_rate}%). K/D wyniosło {m.kd_ratio} przy średnim ratingu {m.avg_rating} i ADR {m.avg_adr}; "
             f"HS% na poziomie {m.hs_pct}%. Form score to {m.form_score}/100, a trend ratingu {trend}.")
        if m.best_map and m.worst_map and m.best_map != m.worst_map:
            s += f" Najlepsza mapa to {m.best_map}, najsłabsza {m.worst_map}."
        s += (f" Rekomendacja: {'utrzymać obecny rytm gry' if m.form_trend != 'DOWN' else 'skrócić sesje i wrócić do treningu aimu'}"
              f"{f' oraz banować {m.worst_map} w veto' if m.worst_map and m.worst_map != m.best_map else ''}.")
        return s

    if isinstance(metrics, EcommerceMetrics):
        m = metrics
        if m.orders_total == 0:
            return "Brak zamówień w analizowanym pliku — streszczenie niedostępne."
        counts = (f"zrealizowane {m.orders_completed}, oczekujące {m.orders_pending}, zwroty {m.orders_refunded}, "
                  f"anulowane {m.orders_cancelled}"
                  + (f", nierozpoznany status {m.orders_unknown_status}" if m.orders_unknown_status else "")
                  + (f", bez statusu w pliku {m.orders_unreported}" if m.orders_unreported else ""))
        s = (f"Raport{who}: liczba zamówień {m.orders_total} ({counts}). Przychód wyniósł {_pln(m.revenue_total)} "
             f"(w tym oczekujące {_pln(m.revenue_pending)}"
             + (f", bez statusu w pliku {_pln(m.revenue_unreported)}" if m.orders_unreported else "") + ")"
             + (f" przy koszcie {_pln(m.cost_total)}, co daje zysk {_pln(m.profit_total)} i marżę {pct(m.margin_pct, 2)}. "
                if m.profit_total is not None else "; koszt, zysk i marża są nieokreślone (brak kosztów w części wierszy). ")
             + f"Średnia wartość zamówienia to {'n/d' if m.avg_order_value is None else _pln(m.avg_order_value)}, średni rabat {pct(m.avg_discount_pct, 2)}.")
        if m.loss_orders_count:
            s += (f" {loss_orders_pl(m.loss_orders_count)} z ustalonym kosztem o łącznym wyniku "
                  f"{_pln(m.loss_orders_total)} — do sprawdzenia.")
        if m.wow and m.wow_basis == "ok":
            w = m.wow
            dr = w["revenue_delta_pct"]
            kier = "wzrósł" if (dr or 0) > 0 else "spadł" if (dr or 0) < 0 else "nie zmienił się"
            s += (f" Tydzień {w['week']} vs {w['prev_week']}: przychód {kier}"
                  f"{f' o {pct(abs(dr))}' if dr else ''}, marża {pct(w['margin_prev'])} → {pct(w['margin_pct'])}"
                  f"{' (ostatni tydzień niepełny)' if w.get('partial_week') else ''}.")
        if m.top_categories:
            top = m.top_categories[0]
            s += (f" Największą kategorią jest {top['category']} ({pct(top['revenue_share_pct'])} przychodu, "
                  f"marża {pct(top['margin_pct'])}).")
        # rekomendacja tylko wtedy, gdy wynika z danych raportu; bez niej streszczenie konczy sie faktami
        rec = None
        if m.profit_total is None:
            rec = "uzupełnić koszty brakujących wierszy przed oceną zysku i marży"
        elif m.loss_orders_count:
            rec = "przejrzeć zamówienia stratne wskazane w raporcie, bez wniosku o przyczynie"
        if rec:
            s += f" Rekomendacja: {rec}."
        if basis_notes(m):
            s += " Ograniczenia wniosków opisuje sekcja „Podstawa wniosków” raportu."
        return s

    if isinstance(metrics, UkscMetrics):
        m = metrics
        s = (f"Stacja {m.host}: {m.checks_total} kontroli technicznych, z czego {m.passed + m.failed + m.warned} "
             f"udokumentowanych automatycznie ({m.coverage_pct}% pokrycia), {m.manual} wymaga poświadczenia dokumentem")
        if m.na_no_admin:
            s += f", {m.na_no_admin} nie zebrano (collector bez uprawnień administratora)"
        s += f". Wynik kontroli automatycznych: {m.passed} PASS, {m.failed} FAIL, {m.warned} WARN ({m.pass_pct}% PASS)."
        if m.failed_controls:
            ids = ", ".join(str(c["control_id"]) for c in m.failed_controls[:5])
            s += f" Do naprawy w pierwszej kolejności: {ids}."
        if m.diff_vs_previous:
            d = m.diff_vs_previous
            s += f" Względem poprzedniego runu: poprawione {len(d['improved'])}, regresje {len(d['regressed'])}."
        s += " Raport dokumentuje stan techniczny stacji (zapis wg art. 10 UKSC); nie zastępuje oceny prawnej SZBI."
        return s

    return "Streszczenie niedostępne dla tego typu metryk."
