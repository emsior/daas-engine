"""Katalog tekstow raportu (PL i EN).

Jedno zrodlo napisow widocznych w Markdown, HTML i polach czytelnych dla czlowieka w JSON
(narracja, notatki anomalii, etykiety). Jezyk inny niz `en` jest traktowany jak `pl`, zeby
domyslne locale organizacji nie zmienilo istniejacego raportu.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.reporting.fmt import missing_label, pct, pln, pp

_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::\d{2})?)?")
_EN_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_DATE_COLUMNS = frozenset({"date", "week_start", "played_at"})


def normalize_language(language: str | None) -> str:
    return "en" if language == "en" else "pl"


#: Etykiety kolumn. Klucz zostaje nazwa pola w danych; zmienia sie tylko naglowek.
HEADERS: dict[str, dict[str, str]] = {
    "pl": {
        "week": "tydzień", "week_start": "początek", "days": "dni", "orders": "zamówienia",
        "revenue": "przychód", "profit": "zysk", "margin_pct": "marża", "aov": "śr. wartość",
        "category": "kategoria", "revenue_share_pct": "udział %", "product": "produkt", "units": "sztuki",
        "order_id": "nr zam.", "date": "data", "cost": "koszt", "discount": "rabat",
        "type": "typ", "discount_pct": "rabat", "note": "uwaga",
        "map": "mapa", "matches": "mecze", "win_rate": "% wygranych", "avg_rating": "śr. rating",
        "avg_adr": "śr. ADR", "kd": "K/D", "played_at": "data", "opponent": "przeciwnik",
        "result": "wynik", "score_team": "rundy (my)", "score_opponent": "rundy (rywal)",
        "kills": "zabójstwa", "deaths": "śmierci", "rating": "rating", "adr": "ADR",
        "metryka": "metryka", "wartość": "wartość",
    },
    "en": {
        "week": "week", "week_start": "week start", "days": "days", "orders": "orders",
        "revenue": "revenue", "profit": "profit", "margin_pct": "margin", "aov": "avg. value",
        "category": "category", "revenue_share_pct": "share %", "product": "product", "units": "units",
        "order_id": "order", "date": "date", "cost": "cost", "discount": "discount",
        "type": "type", "discount_pct": "discount", "note": "note",
        "map": "map", "matches": "matches", "win_rate": "win rate", "avg_rating": "avg. rating",
        "avg_adr": "avg. ADR", "kd": "K/D", "played_at": "date", "opponent": "opponent",
        "result": "result", "score_team": "rounds (us)", "score_opponent": "rounds (opponent)",
        "kills": "kills", "deaths": "deaths", "rating": "rating", "adr": "ADR",
        "metryka": "metric", "wartość": "value",
    },
}


# Teksty z {polami}. Wersja PL jest dotychczasowym zdaniem raportu (bajt w bajt po zlozeniu).
CATALOG: dict[str, dict[str, str]] = {
    "no_data": {"pl": "_brak danych_", "en": "_no data_"},
    "field_field": {"pl": "pole", "en": "field"},
    "field_value": {"pl": "wartość", "en": "value"},
    "field_client": {"pl": "klient", "en": "client"},
    "field_source": {"pl": "źródło danych", "en": "data source"},
    "field_source_detail": {"pl": "szczegół źródła", "en": "source detail"},
    "field_records": {"pl": "rekordów", "en": "records"},
    "field_generated": {"pl": "wygenerowano", "en": "generated"},
    "section_verdict": {"pl": "WNIOSEK", "en": "VERDICT"},
    "section_metrics": {"pl": "Metryki zbiorcze", "en": "Summary metrics"},
    "section_wow": {"pl": "Tydzień do tygodnia", "en": "Week over week"},
    "section_categories": {"pl": "Top kategorie", "en": "Top categories"},
    "section_products": {"pl": "Top produkty", "en": "Top products"},
    "section_losses": {"pl": "Zamówienia stratne", "en": "Loss-making orders"},
    "section_anomalies": {"pl": "Anomalie", "en": "Anomalies"},
    "section_actions": {"pl": "PRAKTYCZNE WNIOSKI", "en": "PRACTICAL TAKEAWAYS"},
    "section_maps": {"pl": "Mapy", "en": "Maps"},
    "section_last5": {"pl": "Ostatnie 5 meczów", "en": "Last 5 matches"},
    "verdict_margin_unknown": {"pl": "MARŻA NIEOKREŚLONA", "en": "MARGIN UNDEFINED"},
    "verdict_margin_healthy": {"pl": "MARŻA ZDROWA", "en": "HEALTHY MARGIN"},
    "verdict_margin_pressure": {"pl": "MARŻA POD PRESJĄ", "en": "MARGIN UNDER PRESSURE"},
    "verdict_margin_critical": {"pl": "MARŻA KRYTYCZNA", "en": "CRITICAL MARGIN"},
    "verdict_form_high": {"pl": "FORMA WYSOKA", "en": "STRONG FORM"},
    "verdict_form_stable": {"pl": "FORMA STABILNA", "en": "STEADY FORM"},
    "verdict_form_low": {"pl": "FORMA SŁABA", "en": "WEAK FORM"},
    "ecom_verdict": {
        "pl": "**{verdict}** — marża **{margin}**, przychód **{revenue}**, zysk **{profit}**, "
              "{loss_n} zamówień stratnych (łącznie {loss}).\n\n",
        "en": "**{verdict}** — margin **{margin}**, revenue **{revenue}**, profit **{profit}**, "
              "{loss_n} loss-making orders (total {loss}).\n\n",
    },
    "partial_week": {"pl": " — ⚠ ostatni tydzień niepełny", "en": " — ⚠ last week is incomplete"},
    "ecom_wow": {
        "pl": "**Tydzień {week} vs {prev}:** przychód {rev_delta} ({rev} vs {rev_prev}), "
              "zysk {profit_delta}, marża {margin_delta} ({margin} vs {margin_prev}), "
              "zamówienia {orders} vs {orders_prev}{partial}.\n\n",
        "en": "**Week {week} vs {prev}:** revenue {rev_delta} ({rev} vs {rev_prev}), "
              "profit {profit_delta}, margin {margin_delta} ({margin} vs {margin_prev}), "
              "orders {orders} vs {orders_prev}{partial}.\n\n",
    },
    "m_orders": {"pl": "Zamówienia (wszystkie)", "en": "Orders (all)"},
    "m_status": {"pl": "Completed / refunded / cancelled", "en": "Completed / refunded / cancelled"},
    "m_revenue": {"pl": "Przychód", "en": "Revenue"},
    "m_cost": {"pl": "Koszt", "en": "Cost"},
    "m_profit": {"pl": "Zysk", "en": "Profit"},
    "m_margin": {"pl": "Marża", "en": "Margin"},
    "m_aov": {"pl": "Średnia wartość zamówienia", "en": "Average order value"},
    "m_discount": {"pl": "Średni rabat", "en": "Average discount"},
    "one_week": {
        "pl": "_Jeden tydzień w danych — porównanie tydzień-do-tygodnia pojawi się od drugiego tygodnia._",
        "en": "_One week in the data — a week-over-week comparison appears from the second week._",
    },
    "no_revenue_category": {
        "pl": "_n/d — kategoria bez przychodu (marża nieokreślona)._",
        "en": "_n/a — category with no revenue (margin undefined)._",
    },
    "act_revenue_drop": {
        "pl": "- Przychód spadł o {delta} tydzień do tygodnia ({prev} → {cur}) — "
              "sprawdź w tym tygodniu: ruch/reklamy, dostępność top produktów, konkurencję cenową.\n",
        "en": "- Revenue fell by {delta} week over week ({prev} → {cur}) — "
              "this week check traffic and ads, availability of the top products, and competitor pricing.\n",
    },
    "act_margin_drop": {
        "pl": "- Marża spadła o {delta} ({prev} → {cur}) — przejrzyj rabaty i koszty zakupu z ostatniego tygodnia.\n",
        "en": "- Margin fell by {delta} ({prev} → {cur}) — review last week's discounts and purchase costs.\n",
    },
    "act_margin_rise": {
        "pl": "- Marża wzrosła o {delta} ({prev} → {cur}) — utrzymaj politykę rabatową z tego tygodnia.\n",
        "en": "- Margin rose by {delta} ({prev} → {cur}) — keep this week's discount policy.\n",
    },
    "act_block_discount": {
        "pl": "- Zablokuj rabaty > 20% na **{product}** — każde takie zamówienie kończy się stratą.\n",
        "en": "- Block discounts above 20% on **{product}** — every such order ends at a loss.\n",
    },
    "act_margin_floor": {
        "pl": "- Ustaw twardy floor marży 5% w koszyku; {n} zamówień by go nie przeszło.\n",
        "en": "- Set a hard 5% margin floor in the cart; {n} orders would have been stopped.\n",
    },
    "act_concentration": {
        "pl": "- **{category}** = {share} przychodu — koncentracja ryzyka, dywersyfikuj ofertę lub zabezpiecz dostawcę.\n",
        "en": "- **{category}** = {share} of revenue — concentration risk; broaden the range or secure the supplier.\n",
    },
    "act_refunds": {
        "pl": "- {n} zwrot(y) — sprawdź opis/foto produktu, zwroty to najtańszy do naprawienia wyciek marży.\n",
        "en": "- {n} refund(s) — check the product description and photos; refunds are the cheapest margin leak to fix.\n",
    },
    "act_next_run": {
        "pl": "- Kolejny run: tygodniowo (poniedziałek 07:00) przez n8n — sekcja „Tydzień do tygodnia” "
              "porówna się automatycznie.\n",
        "en": "- Next run: weekly (Monday 07:00) through n8n — the “Week over week” section "
              "updates the comparison automatically.\n",
    },
    "cs2_verdict": {
        "pl": "**{verdict}** — form score **{score}/100**, trend **{trend}**, "
              "win rate {win_rate}% z {matches} meczów, K/D {kd}, rating {rating}.\n\n",
        "en": "**{verdict}** — form score **{score}/100**, trend **{trend}**, "
              "win rate {win_rate}% from {matches} matches, K/D {kd}, rating {rating}.\n\n",
    },
    "m_matches": {"pl": "Mecze (W/L/T)", "en": "Matches (W/L/T)"},
    "m_win_rate": {"pl": "Win rate", "en": "Win rate"},
    "m_kd": {"pl": "K/D", "en": "K/D"},
    "m_assists": {"pl": "Asysty", "en": "Assists"},
    "m_avg_rating": {"pl": "Avg rating", "en": "Avg rating"},
    "m_avg_adr": {"pl": "Avg ADR", "en": "Avg ADR"},
    "m_hs": {"pl": "HS%", "en": "HS%"},
    "m_form": {"pl": "Form score", "en": "Form score"},
    "m_maps": {"pl": "Najlepsza / najgorsza mapa", "en": "Best / worst map"},
    "act_train_map": {
        "pl": "- Trenuj **{worst}** (najsłabszy WR) albo banuj ją w veto; graj **{best}** gdy masz wybór.\n",
        "en": "- Practise **{worst}** (weakest win rate) or ban it in the veto; play **{best}** when you can choose.\n",
    },
    "act_trend_down": {
        "pl": "- Trend ratingu spada — ogranicz sesje do 2-3 meczów i wróć do DM/aim-trainera przed kolejną serią.\n",
        "en": "- The rating trend is down — cap sessions at 2-3 matches and return to deathmatch before the next series.\n",
    },
    "act_trend_up": {
        "pl": "- Trend rośnie — to moment na granie rankingowych / turniejowych meczów, nie na eksperymenty.\n",
        "en": "- The trend is up — play ranked or tournament matches now, not experiments.\n",
    },
    "act_hs": {
        "pl": "- HS% {hs}% poniżej 45% — 15 min crosshair-placement dziennie przez tydzień.\n",
        "en": "- HS% {hs}% is below 45% — 15 minutes of crosshair placement a day for a week.\n",
    },
    "act_cs2_next": {
        "pl": "- Kolejny run pipeline'u po 5 nowych meczach, żeby form score był porównywalny okno-do-okna.\n",
        "en": "- Run the pipeline again after 5 new matches so the form score stays comparable window to window.\n",
    },
    "note_loss": {
        "pl": "strata {amount} przy rabacie {discount}",
        "en": "loss of {amount} at a discount of {discount}",
    },
    "note_discount": {
        "pl": "rabat {discount} zjada marżę do {margin}",
        "en": "discount of {discount} cuts the margin to {margin}",
    },
    "note_margin": {
        "pl": "marża {margin} vs mediana kategorii {median}",
        "en": "margin {margin} vs the category median {median}",
    },
    "note_revenue": {
        "pl": "przychód {revenue} > próg {threshold}",
        "en": "revenue {revenue} > threshold {threshold}",
    },
    "llm_annotation": {
        "pl": "streszczenie wygenerowane przez model",
        "en": "summary generated by the model",
    },
    "template_annotation": {"pl": "streszczenie: TEMPLATE", "en": "summary: TEMPLATE"},
    "summary_title": {"pl": "Streszczenie", "en": "Summary"},
    "summary_source": {"pl": "źródło streszczenia: {source}", "en": "summary source: {source}"},
    "summary_numbers": {
        "pl": "liczby pochodzą wyłącznie z policzonych metryk",
        "en": "figures come only from the computed metrics",
    },
    "html_generated": {"pl": "wygenerowano {stamp} UTC", "en": "generated {stamp} UTC"},
    "html_footer": {
        "pl": "DaaS Engine · raport wygenerowany automatycznie · liczby z DuckDB, narracja opisowa",
        "en": "DaaS Engine · report generated automatically · figures from DuckDB, narrative is descriptive",
    },
    "nar_ecom_empty": {
        "pl": "Brak zamówień w analizowanym pliku — streszczenie niedostępne.",
        "en": "No orders in the file being analysed — summary unavailable.",
    },
    "nar_ecom_who": {"pl": " dla {name}", "en": " for {name}"},
    "nar_ecom_open": {
        "pl": "Raport{who} obejmuje {orders} zamówień ({completed} zrealizowanych, "
              "{refunded} zwrotów, {cancelled} anulowanych). Przychód wyniósł {revenue} "
              "przy koszcie {cost}, co daje zysk {profit} i marżę {margin}. "
              "Średnia wartość zamówienia to {aov}, średni rabat {discount}.",
        "en": "The report{who} covers {orders} orders ({completed} completed, "
              "{refunded} refunded, {cancelled} cancelled). Revenue was {revenue} "
              "at a cost of {cost}, which gives profit of {profit} and a margin of {margin}. "
              "Average order value is {aov}, average discount {discount}.",
    },
    "nar_ecom_loss": {
        "pl": " Wykryto {n} zamówień stratnych o łącznym wyniku {total} — to pierwszy obszar do naprawy.",
        "en": " Found {n} loss-making orders with a combined result of {total} — the first area to fix.",
    },
    "nar_up": {"pl": "wzrósł", "en": "rose"},
    "nar_down": {"pl": "spadł", "en": "fell"},
    "nar_flat": {"pl": "nie zmienił się", "en": "was unchanged"},
    "nar_by": {"pl": " o {amount}", "en": " by {amount}"},
    "nar_partial_week": {"pl": " (ostatni tydzień niepełny)", "en": " (last week is incomplete)"},
    "nar_ecom_wow": {
        "pl": " Tydzień {week} vs {prev}: przychód {direction}{delta}, marża {margin_prev} → {margin}{partial}.",
        "en": " Week {week} vs {prev}: revenue {direction}{delta}, margin {margin_prev} → {margin}{partial}.",
    },
    "nar_ecom_top": {
        "pl": " Największą kategorią jest {category} ({share} przychodu, marża {margin}).",
        "en": " The largest category is {category} ({share} of revenue, margin {margin}).",
    },
    "nar_ecom_rec_loss": {
        "pl": "ograniczyć rabaty na produktach, które generują straty",
        "en": "limit discounts on products that generate losses",
    },
    "nar_ecom_rec_ok": {
        "pl": "utrzymać politykę cenową i monitorować marżę tydzień do tygodnia",
        "en": "keep the pricing policy and watch the margin week over week",
    },
    "nar_ecom_rec": {"pl": " Rekomendacja: {rec}.", "en": " Recommendation: {rec}."},
    "nar_cs2_empty": {
        "pl": "Brak meczów w analizowanym oknie — streszczenie niedostępne.",
        "en": "No matches in the window being analysed — summary unavailable.",
    },
    "trend_up": {"pl": "rośnie", "en": "is rising"},
    "trend_down": {"pl": "spada", "en": "is falling"},
    "trend_flat": {"pl": "jest stabilny", "en": "is steady"},
    "nar_cs2_open": {
        "pl": "W analizowanym oknie rozegrano {matches} meczów (bilans {wins}-{losses}-{ties}, "
              "win rate {win_rate}%). K/D wyniosło {kd} przy średnim ratingu {rating} i ADR {adr}; "
              "HS% na poziomie {hs}%. Form score to {form}/100, a trend ratingu {trend}.",
        "en": "The window contains {matches} matches (record {wins}-{losses}-{ties}, "
              "win rate {win_rate}%). K/D was {kd} at an average rating of {rating} and ADR {adr}; "
              "HS% is {hs}%. Form score is {form}/100, and the rating trend {trend}.",
    },
    "nar_cs2_maps": {
        "pl": " Najlepsza mapa to {best}, najsłabsza {worst}.",
        "en": " The best map is {best}, the weakest is {worst}.",
    },
    "nar_cs2_keep": {"pl": "utrzymać obecny rytm gry", "en": "keep the current play rhythm"},
    "nar_cs2_train": {"pl": "skrócić sesje i wrócić do treningu aimu", "en": "shorten sessions and return to aim practice"},
    "nar_cs2_ban": {"pl": " oraz banować {map} w veto", "en": " and ban {map} in the veto"},
    "nar_cs2_rec": {"pl": " Rekomendacja: {rec}{ban}.", "en": " Recommendation: {rec}{ban}."},
    "nar_uksc_open": {
        "pl": "Stacja {host}: {checks} kontroli technicznych, z czego {documented} "
              "udokumentowanych automatycznie ({coverage}% pokrycia), {manual} wymaga poświadczenia dokumentem",
        "en": "Host {host}: {checks} technical checks, of which {documented} "
              "were documented automatically ({coverage}% coverage), {manual} need a document as evidence",
    },
    "nar_uksc_no_admin": {
        "pl": ", {n} nie zebrano (collector bez uprawnień administratora)",
        "en": ", {n} were not collected (collector without administrator rights)",
    },
    "nar_uksc_result": {
        "pl": ". Wynik kontroli automatycznych: {passed} PASS, {failed} FAIL, {warned} WARN ({pass_pct}% PASS).",
        "en": ". Automatic check result: {passed} PASS, {failed} FAIL, {warned} WARN ({pass_pct}% PASS).",
    },
    "nar_uksc_fix": {
        "pl": " Do naprawy w pierwszej kolejności: {ids}.",
        "en": " Fix these first: {ids}.",
    },
    "nar_uksc_diff": {
        "pl": " Względem poprzedniego runu: poprawione {improved}, regresje {regressed}.",
        "en": " Against the previous run: improved {improved}, regressions {regressed}.",
    },
    "nar_uksc_close": {
        "pl": " Raport dokumentuje stan techniczny stacji (zapis wg art. 10 UKSC); nie zastępuje oceny prawnej SZBI.",
        "en": " The report documents the technical state of the host (record under UKSC art. 10); "
              "it does not replace a legal assessment of the security management system.",
    },
    "nar_unknown": {
        "pl": "Streszczenie niedostępne dla tego typu metryk.",
        "en": "Summary unavailable for this kind of metrics.",
    },
    "llm_system": {
        "pl": "Jesteś analitykiem biznesowym. Dostajesz JSON z policzonymi metrykami. "
              "Napisz streszczenie wykonawcze po polsku: 3-5 zdań, rzeczowo, bez marketingu, bez nagłówków. "
              "ZASADA BEZWZGLĘDNA: każda liczba w tekście musi pochodzić wprost z JSON — nie licz nic sam, "
              "nie zaokrąglaj inaczej niż w danych, nie wymyślaj wartości. Jeśli czegoś nie ma w JSON, nie wspominaj o tym. "
              "Zakończ jednym zdaniem z najważniejszą rekomendacją.",
        "en": "You are a business analyst. You receive JSON with metrics that are already computed. "
              "Write an executive summary in English: 3-5 sentences, factual, no marketing, no headings. "
              "ABSOLUTE RULE: every number in the text must come straight from the JSON — do not calculate anything, "
              "do not round differently from the data, do not invent values. If something is not in the JSON, do not mention it. "
              "End with one sentence that states the most important recommendation.",
    },
}


def _check_catalog() -> None:
    for key, pair in CATALOG.items():
        if set(pair) != {"pl", "en"}:
            raise RuntimeError(f"catalog entry {key} must have pl and en")
    for language, table in HEADERS.items():
        if set(table) != set(HEADERS["pl"]):
            raise RuntimeError(f"header map {language} does not match pl")


_check_catalog()


class ReportText:
    """Teksty i format liczb dla jednego jezyka raportu."""

    def __init__(self, language: str | None):
        self.language = normalize_language(language)

    def __call__(self, key: str, **kwargs: Any) -> str:
        template = CATALOG[key][self.language]
        return template.format(**kwargs) if kwargs else template

    def money(self, value: Any) -> str:
        return pln(value, language=self.language)

    def pct(self, value: Any, nd: int = 1, *, signed: bool = False) -> str:
        return pct(value, nd, signed=signed, language=self.language)

    def pp(self, value: Any, nd: int = 1) -> str:
        return pp(value, nd, language=self.language)

    def pp_abs(self, value: Any) -> str:
        """Dodatnia wartosc bezwzgledna bez znaku plus, tak jak dotychczasowe wnioski (`8,6 pp`)."""
        return self.pp(abs(float(value))).lstrip("+")

    def missing(self) -> str:
        return missing_label(self.language)

    def headers(self, cols: list[str]) -> list[str]:
        table = HEADERS[self.language]
        return [table.get(col, col) for col in cols]

    def html_stamp(self, now: datetime) -> str:
        """Znacznik czasu w stopce HTML. PL zostaje `%Y-%m-%d %H:%M`."""
        if self.language == "en":
            return f"{now.day} {_EN_MONTHS[now.month - 1]} {now.year}, {now:%H:%M}"
        return now.strftime("%Y-%m-%d %H:%M")

    def cell(self, column: str, value: Any) -> str | None:
        """Data po angielsku (`1 Aug 2026`). PL zwraca None — komorka zostaje tak, jak w danych."""
        if self.language != "en" or column not in _DATE_COLUMNS or not isinstance(value, str):
            return None
        match = _DATE.fullmatch(value.strip())
        if match is None:
            return None
        month = int(match.group(2))
        day = int(match.group(3))
        if not 1 <= month <= 12 or not 1 <= day <= 31:
            return None
        shown = f"{day} {_EN_MONTHS[month - 1]} {match.group(1)}"
        if match.group(4):
            shown += f", {match.group(4)}:{match.group(5)}"
        return shown


def messages(language: str | None) -> ReportText:
    return ReportText(language)
