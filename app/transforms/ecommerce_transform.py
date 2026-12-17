"""Agregacje analityczne E-Commerce: przychód, marża, anomalie stratne, top kategorie."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from app.core.models import EcommerceMetrics
from app.reporting.fmt import pct, pln, sanitize_floats

# Statusy liczone do przychodu/zysku (refund/cancel wykluczone z P&L, ale raportowane).
# "unknown" (status nierozpoznany przez mapper) tez jest poza wynikiem i jest pokazany osobno.
REVENUE_STATUSES = {"completed", "pending"}

#: Prog "glebokiego" rabatu w zestawieniu zamowien stratnych do sprawdzenia (bez porady o blokadzie).
DEEP_DISCOUNT = 0.20

Period = tuple[date | None, date | None]


def detect_anomalies(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Wykrywanie anomalii:
    - NEGATIVE_PROFIT: zysk < 0
    - DEEP_DISCOUNT: rabat >= 25%
    - MARGIN_OUTLIER: marża poniżej (mediana - 2*MAD) w danej kategorii
    - REVENUE_OUTLIER: przychód > Q3 + 1.5*IQR
    Wiersze z ujemnym przychodem (korekty/zwroty) nie są analizowane — to nie są transakcje sprzedaży.
    Anomalie oparte na zysku i marży licza tylko wiersze ze znanym kosztem (`cost_origin` != "missing").
    """
    df = df[df["revenue"] >= 0]
    if df.empty:
        return []
    out: list[dict[str, Any]] = []
    df = df.copy()
    df["margin_pct"] = df.apply(lambda r: 100 * r["profit"] / r["revenue"] if r["revenue"] else 0.0, axis=1)
    known = df["cost_origin"].ne("missing") if "cost_origin" in df.columns else pd.Series(True, index=df.index)
    kdf = df[known]

    def add(row: pd.Series, kind: str, note: str) -> None:
        cost_known = bool(known.loc[row.name])
        out.append({
            "order_id": row["order_id"], "type": kind, "product": row["product"],
            "category": row["category"], "revenue": round(float(row["revenue"]), 2),
            "profit": round(float(row["profit"]), 2) if cost_known else None,
            "discount_pct": round(100 * float(row["discount"]), 1),
            "note": note,
        })

    for _, r in kdf[kdf["profit"] < 0].iterrows():
        add(r, "NEGATIVE_PROFIT", f"strata {pln(-r['profit'])} przy rabacie {pct(100 * r['discount'], 0)}")
    for _, r in kdf[(kdf["discount"] >= 0.25) & (kdf["profit"] >= 0)].iterrows():
        add(r, "DEEP_DISCOUNT", f"rabat {pct(100 * r['discount'], 0)} oraz marża {pct(r['margin_pct'])}")

    for _cat, g in kdf.groupby("category"):
        if len(g) < 3:
            continue
        med = g["margin_pct"].median()
        mad = (g["margin_pct"] - med).abs().median() or 1.0
        thr = med - 2 * mad
        for _, r in g[(g["margin_pct"] < thr) & (g["profit"] >= 0)].iterrows():
            add(r, "MARGIN_OUTLIER", f"marża {pct(r['margin_pct'])} vs mediana kategorii {pct(med)}")

    q1, q3 = df["revenue"].quantile([0.25, 0.75])
    hi = q3 + 1.5 * (q3 - q1)
    for _, r in df[df["revenue"] > hi].iterrows():
        add(r, "REVENUE_OUTLIER", f"przychód {pln(r['revenue'])} > próg {pln(hi)}")
    return out


def week_coverage(week_start: date, period: Period | None, export: Period | None = None) -> str:
    """Pokrycie tygodnia ISO (pon–nd) danymi wyniku.

    "partial" = filtr okresu runu (`period`) albo potwierdzony zakres eksportu (`export`) ucina tydzien;
    "full" = tydzien w calosci w potwierdzonym zakresie eksportu (i nie uciety filtrem);
    "unknown" = brak potwierdzonego zakresu eksportu — filtr okresu runu nie mowi, co jest w pliku."""
    week_end = week_start + timedelta(days=6)
    for rng in (period, export):
        if not rng:
            continue
        start, end = rng
        if (start is not None and week_start < start) or (end is not None and week_end > end):
            return "partial"
    if export and export[0] is not None and export[1] is not None:
        return "full"
    return "unknown"


def _week_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Dodaje `_d`, `week` (ISO) i `week_start` (poniedzialek); wiersze bez daty odpadaja."""
    d = pd.to_datetime(frame["date"], errors="coerce")
    g = frame.assign(_d=d).dropna(subset=["_d"])
    if g.empty:
        return g.assign(week=pd.Series(dtype=str), week_start=pd.Series(dtype=object))
    iso = g["_d"].dt.isocalendar()
    return g.assign(week=iso["year"].astype(str) + "-W" + iso["week"].astype(int).map(lambda w: f"{w:02d}"),
                    week_start=(g["_d"] - pd.to_timedelta(g["_d"].dt.weekday, unit="D")).dt.date)


def _missing_cost(frame: pd.DataFrame) -> pd.Series:
    return frame["cost_origin"].eq("missing")


def weekly_breakdown(pnl: pd.DataFrame, period: Period | None = None,
                     export: Period | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Agregacja per tydzień ISO (pon–nd) + delta ostatni vs poprzedni tydzień.
    Zwraca ([], None) gdy brak dat. `wow` = None, gdy w danych jest mniej niż 2 tygodnie.
    Kazdy tydzien dostaje `coverage` (patrz `week_coverage`). Tydzien z wierszem bez kosztu ma zysk i marze None,
    a delty zysku i marzy w `wow` sa wtedy None (brak podstawy, nie zero)."""
    if pnl.empty or "date" not in pnl.columns:
        return [], None
    g = _week_columns(pnl.assign(_missing=_missing_cost(pnl)))
    if g.empty:
        return [], None
    agg = (g.groupby(["week", "week_start"])
             .agg(orders=("order_id", "count"), revenue=("revenue", "sum"), profit=("profit", "sum"),
                  days=("_d", lambda x: int(x.dt.date.nunique())), _missing=("_missing", "any"))
             .reset_index().sort_values("week"))
    # przychod tygodnia <= 0: marza nieokreslona (None), nie 0 % — zmiana marzy tez None
    agg["margin_pct"] = (100 * agg["profit"] / agg["revenue"].where(agg["revenue"] > 0)).round(1)
    agg["aov"] = (agg["revenue"] / agg["orders"]).round(2)
    agg["coverage"] = [week_coverage(ws, period, export) for ws in agg["week_start"]]
    agg["week_start"] = agg["week_start"].astype(str)
    agg = agg.round(2)
    agg["profit"] = agg["profit"].astype(object).where(~agg["_missing"], None)
    agg["margin_pct"] = agg["margin_pct"].astype(object).where(~agg["_missing"] & agg["margin_pct"].notna(), None)
    weekly = agg.drop(columns="_missing").to_dict(orient="records")
    if len(weekly) < 2:
        return weekly, None
    last, prev = weekly[-1], weekly[-2]
    export_confirmed = bool(export) and export[0] is not None and export[1] is not None

    def pct_delta(a: float | None, b: float | None) -> float | None:
        return round(100 * (a - b) / b, 1) if a is not None and b else None

    margins = last["margin_pct"] is not None and prev["margin_pct"] is not None
    wow = {
        "week": last["week"], "prev_week": prev["week"],
        "revenue": last["revenue"], "revenue_prev": prev["revenue"],
        "revenue_delta_pct": pct_delta(last["revenue"], prev["revenue"]),
        "profit": last["profit"], "profit_prev": prev["profit"], "profit_delta_pct": pct_delta(last["profit"], prev["profit"]),
        "orders": last["orders"], "orders_prev": prev["orders"], "orders_delta": int(last["orders"] - prev["orders"]),
        "margin_pct": last["margin_pct"], "margin_prev": prev["margin_pct"],
        "margin_delta_pp": round(last["margin_pct"] - prev["margin_pct"], 1) if margins else None,
        # przy potwierdzonym zakresie decyduje pokrycie tygodnia (niedziela bez sprzedazy nie czyni go niepelnym);
        # bez potwierdzenia — heurystyka po liczbie dni ze sprzedaza
        "partial_week": (last["coverage"] != "full" if export_confirmed
                         else bool(last["days"] < 7 and len(weekly) >= 2 and last["days"] < prev["days"])),
    }
    return weekly, wow


def _range_end(period: Period | None, export: Period) -> date:
    """Koniec zakresu wyniku: koniec potwierdzonego eksportu zawezony filtrem okresu runu."""
    end = export[1]
    if period and period[1] is not None and period[1] < end:
        end = period[1]
    return end


def _wow_basis(weekly: list[dict[str, Any]], wow: dict[str, Any] | None, export: Period | None,
               period: Period | None, df_weeks: pd.DataFrame) -> str:
    """Czy porownanie tydzien-do-tygodnia ma podstawe: "ok" albo kod powodu (pierwszy niespelniony warunek).

    `df_weeks` = wszystkie wiersze pliku (takze poza wynikiem) z kolumna `week`."""
    if not wow:
        return "no_comparison"
    if not export:
        return "export_coverage_unconfirmed"
    prev_start = date.fromisoformat(weekly[-2]["week_start"])
    last_start = date.fromisoformat(weekly[-1]["week_start"])
    if last_start - prev_start != timedelta(days=7):
        return "weeks_not_adjacent"
    if any((w.get("revenue") or 0) <= 0 for w in weekly[-2:]):
        return "non_positive_revenue"
    if any(w.get("coverage") != "full" for w in weekly[-2:]) or wow.get("partial_week") is not False:
        return "partial_week"
    if last_start + timedelta(days=6) != _range_end(period, export):
        # po ostatnim tygodniu ze sprzedaza zakres trwa dalej (np. pusty ostatni tydzien eksportu)
        return "last_week_not_range_end"
    rows = df_weeks[df_weeks["week"].isin({wow["week"], wow["prev_week"]})]
    in_result = rows[rows["status"].isin(REVENUE_STATUSES)]
    if (rows["status"].isin({"pending", "unknown"}).any() or rows["status_origin"].eq("generated").any()
            or _missing_cost(in_result).any()):
        # mieszane oczekujace, nierozpoznany albo dopelniony status, brak kosztu: dane niesprawdzone
        return "unverified_data"
    return "ok"


def _loss_review(loss: pd.DataFrame, profit_verified: bool) -> tuple[str, dict[str, Any] | None]:
    """Zamowienia stratne ze znanym kosztem do sprawdzenia: (kod podstawy porady o rabatach, liczby).

    Raport nie formuluje porady o rabatach: wspolwystepowanie straty i rabatu (nawet wielokrotne) nie dowodzi
    zwiazku przyczynowego. Kod mowi, dlaczego porady nie ma; liczby pokazuja znane straty do sprawdzenia."""
    if loss.empty:
        return ("no_loss_orders" if profit_verified else "cost_missing"), None
    deep = loss[loss["discount"] > DEEP_DISCOUNT]
    review = {"known_loss_orders": int(len(loss)), "known_loss_total": round(float(loss["profit"].sum()), 2),
              "deep_discount_loss_orders": int(len(deep)),
              "deep_discount_loss_total": round(float(deep["profit"].sum()), 2),
              "discount_threshold_pct": round(100 * DEEP_DISCOUNT)}
    return ("no_causal_basis" if profit_verified else "cost_missing"), review


def _profit_by(frame: pd.DataFrame, key: str, extra: dict[str, tuple[str, str]] | None = None) -> pd.DataFrame:
    """Grupowanie z zyskiem; grupa z wierszem bez kosztu ma zysk i marze None (nie liczba z kosztem 0)."""
    agg = (frame.assign(_missing=_missing_cost(frame)).groupby(key)
                .agg(orders=("order_id", "count"), **(extra or {}), revenue=("revenue", "sum"), profit=("profit", "sum"),
                     _missing=("_missing", "any"))
                .reset_index())
    # przychod grupy = 0 -> marza nieokreslona (None w wyniku), nigdy inf/nan
    agg["margin_pct"] = (100 * agg["profit"] / agg["revenue"].where(agg["revenue"] != 0)).round(1)
    agg[["profit", "margin_pct"]] = agg[["profit", "margin_pct"]].astype(float).where(~agg["_missing"])
    return agg.drop(columns="_missing")


def _as_period(rng: Period | None) -> Period | None:
    return rng if rng and rng != (None, None) else None


def _as_date(value: Any) -> date | None:
    if value is None or (isinstance(value, float) and value != value):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _export_from_records(df: pd.DataFrame) -> Period | None:
    """Zakres eksportu potwierdzony w pliku (mapper: kolumny export_start/export_end, ten sam w kazdym wierszu).

    Wiersz bez zakresu albo rozne zakresy w wierszach = brak potwierdzenia."""
    if df.empty or "export_start" not in df.columns or "export_end" not in df.columns:
        return None
    starts = {_as_date(v) for v in df["export_start"]}
    ends = {_as_date(v) for v in df["export_end"]}
    if len(starts) != 1 or len(ends) != 1 or None in starts or None in ends:
        return None
    return starts.pop(), ends.pop()


def transform_ecommerce(records: list[dict[str, Any]], period: Period | None = None,
                        export_coverage: Period | None = None) -> EcommerceMetrics:
    """`period` = filtr okresu runu (period_from, period_to) — NIE potwierdza, co obejmuje eksport.
    `export_coverage` = osobno potwierdzony zakres eksportu (od, do); bez niego zakres z rekordow (kolumny
    export_start/export_end pliku). Bez potwierdzenia porownanie tygodni nie ma podstawy
    (`wow_basis` = "export_coverage_unconfirmed")."""
    period = _as_period(period)
    df = pd.DataFrame(records)
    export = _as_period(export_coverage) or _export_from_records(df)
    export_confirmed = bool(export) and export[0] is not None and export[1] is not None
    export = export if export_confirmed else None
    period_fields = {
        "period_from": period[0].isoformat() if period and period[0] else None,
        "period_to": period[1].isoformat() if period and period[1] else None,
        "export_coverage": "confirmed" if export_confirmed else "unconfirmed",
        "export_from": export[0].isoformat() if export_confirmed else None,
        "export_to": export[1].isoformat() if export_confirmed else None,
    }
    if df.empty:
        return EcommerceMetrics(
            orders_total=0, orders_completed=0, orders_refunded=0, orders_cancelled=0,
            revenue_total=0.0, cost_total=0.0, profit_total=0.0, margin_pct=None, avg_order_value=None,
            avg_discount_pct=0.0, loss_orders=[], loss_orders_count=0, loss_orders_total=0.0,
            top_categories=[], top_products=[], anomalies=[], weekly=[], wow=None, **period_fields,
        )
    # rekordy spoza mappera (fixture, Apify) nie maja znacznikow pochodzenia -> wartosci domyslne modelu
    for col, default in (("cost_origin", "source"), ("profit_origin", "source"), ("status_origin", "source")):
        if col not in df.columns:
            df[col] = default
        df[col] = df[col].fillna(default)
    for col in ("cost", "profit"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    # jak w mapperze: pusty koszt przy podanym zysku = koszt odzyskany z zysku, odwrotnie zysk z kosztu
    # (rekordy z mappera maja juz oba pola, wiec zmiana dotyczy tylko zrodel bez znacznikow pochodzenia)
    recovered = df["cost"].isna() & df["profit"].notna()
    df.loc[recovered, "cost"] = df.loc[recovered, "revenue"] - df.loc[recovered, "profit"]
    df.loc[recovered, "cost_origin"] = "derived_from_profit"
    derived = df["profit"].isna() & df["cost"].notna()
    df.loc[derived, "profit"] = df.loc[derived, "revenue"] - df.loc[derived, "cost"]
    df.loc[derived, "profit_origin"] = "derived"
    # brak kosztu i zysku w rekordzie = brak podstawy, takze dla zrodel bez znacznikow pochodzenia
    df.loc[df["cost"].isna() & df["profit"].isna(), "cost_origin"] = "missing"
    df["status"] = df["status"].str.lower()
    pnl = df[df["status"].isin(REVENUE_STATUSES)].copy()
    unknown = df[df["status"] == "unknown"]
    # status dopelniony przez mapper (brak kolumny): kwota w wyniku, ale realizacja niepotwierdzona
    unreported_rows = df["status_origin"].eq("generated") & df["status"].isin(REVENUE_STATUSES)
    completed_rows = df["status"].eq("completed") & ~unreported_rows
    missing = _missing_cost(pnl)
    # Zysk i marza wyniku tylko wtedy, gdy kazdy wiersz wyniku ma znany koszt (zrodlo, jawne zero albo
    # odzyskany z zysku zrodlowego). Brak kosztu != koszt 0: wtedy None/n/d, nie liczba.
    profit_verified = not missing.any()
    known = pnl[~missing]

    revenue = float(pnl["revenue"].sum())
    cost = float(pnl["cost"].sum())
    profit = float(pnl["profit"].sum())

    # Korekta/zwrot (przychod < 0) obniza sumy, ale nie jest "zamowieniem stratnym" do blokowania rabatow.
    loss = known[(known["profit"] < 0) & (known["revenue"] >= 0)].sort_values("profit")
    loss_rows = loss[["order_id", "date", "product", "category", "revenue", "cost", "profit", "discount"]].copy()
    loss_rows["date"] = loss_rows["date"].astype(str)
    loss_rows = loss_rows.round(2)

    by_cat = _profit_by(pnl, "category")
    by_cat["revenue_share_pct"] = (100 * by_cat["revenue"] / revenue).round(1) if revenue else 0.0
    by_cat = by_cat.sort_values("revenue", ascending=False).round(2)

    by_prod = (_profit_by(pnl, "product", {"units": ("quantity", "sum")})
               .drop(columns="margin_pct").sort_values("revenue", ascending=False).head(5).round(2))

    weekly, wow = weekly_breakdown(pnl, period, export)
    cost_origin = pnl["cost_origin"].value_counts()
    advice_basis, review = _loss_review(loss, profit_verified)

    return EcommerceMetrics(
        orders_total=int(len(df)),
        orders_completed=int(completed_rows.sum()),
        orders_refunded=int((df["status"] == "refunded").sum()),
        orders_cancelled=int((df["status"] == "cancelled").sum()),
        revenue_total=round(revenue, 2),
        cost_total=round(cost, 2) if profit_verified else None,
        profit_total=round(profit, 2) if profit_verified else None,
        # przychod calkowity <= 0 (np. korekta znosi sprzedaz) albo zysk niezweryfikowany: marza nieokreslona
        margin_pct=round(100 * profit / revenue, 2) if revenue > 0 and profit_verified else None,
        avg_order_value=round(revenue / len(pnl), 2) if len(pnl) and revenue > 0 else None,
        avg_discount_pct=round(100 * float(pnl["discount"].mean()), 2) if len(pnl) else 0.0,
        loss_orders=sanitize_floats(loss_rows.to_dict(orient="records")),
        loss_orders_count=int(len(loss)),
        loss_orders_total=round(float(loss["profit"].sum()), 2),
        top_categories=sanitize_floats(by_cat.to_dict(orient="records")),
        top_products=sanitize_floats(by_prod.to_dict(orient="records")),
        anomalies=sanitize_floats(detect_anomalies(pnl)),
        weekly=sanitize_floats(weekly),
        wow=sanitize_floats(wow),
        revenue_completed=round(float(df.loc[completed_rows, "revenue"].sum()), 2),
        revenue_unreported=round(float(df.loc[unreported_rows, "revenue"].sum()), 2),
        orders_unreported=int(unreported_rows.sum()),
        revenue_pending=round(float(pnl.loc[pnl["status"] == "pending", "revenue"].sum()), 2),
        orders_pending=int((df["status"] == "pending").sum()),
        orders_unknown_status=int(len(unknown)),
        revenue_unknown_status=round(float(unknown["revenue"].sum()), 2),
        rows_cost_source=int(cost_origin.get("source", 0)),
        rows_cost_explicit_zero=int(cost_origin.get("explicit_zero", 0)),
        rows_cost_derived_from_profit=int(cost_origin.get("derived_from_profit", 0)),
        rows_cost_missing=int(cost_origin.get("missing", 0)),
        rows_profit_from_source=int(pnl["profit_origin"].eq("source").sum()),
        rows_status_generated=int(df["status_origin"].eq("generated").sum()),
        wow_basis=_wow_basis(weekly, wow, export, period, _week_columns(df)),
        discount_advice_basis=advice_basis,
        loss_review=review,
        **period_fields,
    )
