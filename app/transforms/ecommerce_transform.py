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

#: Rabat, od ktorego raport doradza blokade (tresc porady: "Zablokuj rabaty > 20%").
DEEP_DISCOUNT = 0.20

Period = tuple[date | None, date | None]


def detect_anomalies(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Wykrywanie anomalii:
    - NEGATIVE_PROFIT: zysk < 0
    - DEEP_DISCOUNT: rabat >= 25%
    - MARGIN_OUTLIER: marża poniżej (mediana - 2*MAD) w danej kategorii
    - REVENUE_OUTLIER: przychód > Q3 + 1.5*IQR
    Wiersze z ujemnym przychodem (korekty/zwroty) nie są analizowane — to nie są transakcje sprzedaży.
    """
    df = df[df["revenue"] >= 0]
    if df.empty:
        return []
    out: list[dict[str, Any]] = []
    df = df.copy()
    df["margin_pct"] = df.apply(lambda r: 100 * r["profit"] / r["revenue"] if r["revenue"] else 0.0, axis=1)

    def add(row: pd.Series, kind: str, note: str) -> None:
        out.append({
            "order_id": row["order_id"], "type": kind, "product": row["product"],
            "category": row["category"], "revenue": round(float(row["revenue"]), 2),
            "profit": round(float(row["profit"]), 2), "discount_pct": round(100 * float(row["discount"]), 1),
            "note": note,
        })

    for _, r in df[df["profit"] < 0].iterrows():
        add(r, "NEGATIVE_PROFIT", f"strata {pln(-r['profit'])} przy rabacie {pct(100 * r['discount'], 0)}")
    for _, r in df[(df["discount"] >= 0.25) & (df["profit"] >= 0)].iterrows():
        add(r, "DEEP_DISCOUNT", f"rabat {pct(100 * r['discount'], 0)} zjada marżę do {pct(r['margin_pct'])}")

    for _cat, g in df.groupby("category"):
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


def week_coverage(week_start: date, period: Period | None) -> str:
    """Pokrycie tygodnia ISO przez zadeklarowany zakres eksportu.

    "full" = caly tydzien (pon–nd) w zakresie, "partial" = zakres ucina tydzien, "unknown" = brak zakresu
    albo otwarta granica od strony tygodnia (wtedy nie wiadomo, czy eksport obejmuje caly tydzien)."""
    if not period:
        return "unknown"
    start, end = period
    week_end = week_start + timedelta(days=6)
    if (start is not None and week_start < start) or (end is not None and week_end > end):
        return "partial"
    if start is None or end is None:
        return "unknown"
    return "full"


def weekly_breakdown(pnl: pd.DataFrame, period: Period | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Agregacja per tydzień ISO (pon–nd) + delta ostatni vs poprzedni tydzień.
    Zwraca ([], None) gdy brak dat. `wow` = None, gdy w danych jest mniej niż 2 tygodnie.
    Kazdy tydzien dostaje `coverage` (patrz `week_coverage`); pozostale pola bez zmian."""
    if pnl.empty or "date" not in pnl.columns:
        return [], None
    d = pd.to_datetime(pnl["date"], errors="coerce")
    g = pnl.assign(_d=d).dropna(subset=["_d"])
    if g.empty:
        return [], None
    iso = g["_d"].dt.isocalendar()
    g = g.assign(week=iso["year"].astype(str) + "-W" + iso["week"].astype(int).map(lambda w: f"{w:02d}"),
                 week_start=(g["_d"] - pd.to_timedelta(g["_d"].dt.weekday, unit="D")).dt.date)
    agg = (g.groupby(["week", "week_start"])
             .agg(orders=("order_id", "count"), revenue=("revenue", "sum"), profit=("profit", "sum"),
                  days=("_d", lambda x: int(x.dt.date.nunique())))
             .reset_index().sort_values("week"))
    agg["margin_pct"] = (100 * agg["profit"] / agg["revenue"].where(agg["revenue"] != 0)).fillna(0.0).round(1)
    agg["aov"] = (agg["revenue"] / agg["orders"]).round(2)
    agg["coverage"] = [week_coverage(ws, period) for ws in agg["week_start"]]
    agg["week_start"] = agg["week_start"].astype(str)
    agg = agg.round(2)
    weekly = agg.to_dict(orient="records")
    if len(weekly) < 2:
        return weekly, None
    last, prev = weekly[-1], weekly[-2]

    def pct(a: float, b: float) -> float | None:
        return round(100 * (a - b) / b, 1) if b else None

    wow = {
        "week": last["week"], "prev_week": prev["week"],
        "revenue": last["revenue"], "revenue_prev": prev["revenue"], "revenue_delta_pct": pct(last["revenue"], prev["revenue"]),
        "profit": last["profit"], "profit_prev": prev["profit"], "profit_delta_pct": pct(last["profit"], prev["profit"]),
        "orders": last["orders"], "orders_prev": prev["orders"], "orders_delta": int(last["orders"] - prev["orders"]),
        "margin_pct": last["margin_pct"], "margin_prev": prev["margin_pct"],
        "margin_delta_pp": round(last["margin_pct"] - prev["margin_pct"], 1),
        "partial_week": bool(last["days"] < 7 and len(weekly) >= 2 and last["days"] < prev["days"]),
    }
    return weekly, wow


def _wow_basis(weekly: list[dict[str, Any]], wow: dict[str, Any] | None, declared: bool, duplicates: int) -> str:
    """Czy porownanie tydzien-do-tygodnia ma podstawe: "ok" albo kod powodu."""
    if not wow:
        return "no_comparison"
    if duplicates:
        return "duplicate_ids"
    if not declared:
        return "export_range_unknown"
    if any(w.get("coverage") != "full" for w in weekly[-2:]):
        return "partial_week"
    return "ok"


def _discount_advice_basis(loss: pd.DataFrame, pnl: pd.DataFrame, duplicates: int) -> str:
    """Czy porada o rabatach ma podstawe: "ok" albo kod powodu."""
    if loss.empty:
        return "no_loss_orders"
    if duplicates:
        return "duplicate_ids"
    if pnl["cost_origin"].eq("missing").any():
        return "cost_missing"
    if not (loss["discount"] > DEEP_DISCOUNT).any():
        return "loss_without_deep_discount"
    return "ok"


def transform_ecommerce(records: list[dict[str, Any]], period: Period | None = None) -> EcommerceMetrics:
    """`period` = zadeklarowany zakres eksportu (period_from, period_to) runu; None = zakres nieustalony."""
    declared = bool(period) and period != (None, None)
    period = period if declared else None
    period_fields = {
        "export_range": "declared" if declared else "unknown",
        "period_from": period[0].isoformat() if declared and period[0] else None,
        "period_to": period[1].isoformat() if declared and period[1] else None,
    }
    df = pd.DataFrame(records)
    if df.empty:
        return EcommerceMetrics(
            orders_total=0, orders_completed=0, orders_refunded=0, orders_cancelled=0,
            revenue_total=0.0, cost_total=0.0, profit_total=0.0, margin_pct=None, avg_order_value=None,
            avg_discount_pct=0.0, loss_orders=[], loss_orders_count=0, loss_orders_total=0.0,
            top_categories=[], top_products=[], anomalies=[], weekly=[], wow=None, **period_fields,
        )
    # rekordy spoza mappera (fixture, Apify) nie maja znacznikow pochodzenia -> wartosci domyslne modelu
    for col, default in (("cost_origin", "source"), ("profit_origin", "source"),
                         ("duplicate_rows_dropped", 0), ("duplicate_revenue_dropped", 0.0)):
        if col not in df.columns:
            df[col] = default
        df[col] = df[col].fillna(default)
    df["status"] = df["status"].str.lower()
    pnl = df[df["status"].isin(REVENUE_STATUSES)].copy()
    unknown = df[df["status"] == "unknown"]
    duplicates = int(df["duplicate_rows_dropped"].sum())

    revenue = float(pnl["revenue"].sum())
    cost = float(pnl["cost"].sum())
    profit = float(pnl["profit"].sum())

    # Korekta/zwrot (przychod < 0) obniza sumy, ale nie jest "zamowieniem stratnym" do blokowania rabatow.
    loss = pnl[(pnl["profit"] < 0) & (pnl["revenue"] >= 0)].sort_values("profit")
    loss_rows = loss[["order_id", "date", "product", "category", "revenue", "cost", "profit", "discount"]].copy()
    loss_rows["date"] = loss_rows["date"].astype(str)
    loss_rows = loss_rows.round(2)

    by_cat = (
        pnl.groupby("category")
        .agg(orders=("order_id", "count"), revenue=("revenue", "sum"), profit=("profit", "sum"))
        .reset_index()
    )
    # przychod kategorii = 0 -> marza nieokreslona (None w wyniku), nigdy inf/nan
    by_cat["margin_pct"] = (100 * by_cat["profit"] / by_cat["revenue"].where(by_cat["revenue"] != 0)).round(1)
    by_cat["revenue_share_pct"] = (100 * by_cat["revenue"] / revenue).round(1) if revenue else 0.0
    by_cat = by_cat.sort_values("revenue", ascending=False).round(2)

    by_prod = (
        pnl.groupby("product")
        .agg(orders=("order_id", "count"), units=("quantity", "sum"), revenue=("revenue", "sum"), profit=("profit", "sum"))
        .reset_index()
        .sort_values("revenue", ascending=False)
        .head(5)
        .round(2)
    )

    weekly, wow = weekly_breakdown(pnl, period)
    cost_origin = pnl["cost_origin"].value_counts()

    return EcommerceMetrics(
        orders_total=int(len(df)),
        orders_completed=int((df["status"] == "completed").sum()),
        orders_refunded=int((df["status"] == "refunded").sum()),
        orders_cancelled=int((df["status"] == "cancelled").sum()),
        revenue_total=round(revenue, 2),
        cost_total=round(cost, 2),
        profit_total=round(profit, 2),
        # przychod calkowity <= 0 (np. korekta znosi sprzedaz): marza i AOV sa nieokreslone, nie 0,00
        margin_pct=round(100 * profit / revenue, 2) if revenue > 0 else None,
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
        revenue_completed=round(float(pnl.loc[pnl["status"] == "completed", "revenue"].sum()), 2),
        revenue_pending=round(float(pnl.loc[pnl["status"] == "pending", "revenue"].sum()), 2),
        orders_pending=int((df["status"] == "pending").sum()),
        orders_unknown_status=int(len(unknown)),
        revenue_unknown_status=round(float(unknown["revenue"].sum()), 2),
        rows_cost_source=int(cost_origin.get("source", 0)),
        rows_cost_explicit_zero=int(cost_origin.get("explicit_zero", 0)),
        rows_cost_derived_from_profit=int(cost_origin.get("derived_from_profit", 0)),
        rows_cost_missing=int(cost_origin.get("missing", 0)),
        rows_profit_from_source=int(pnl["profit_origin"].eq("source").sum()),
        rows_duplicate_id=duplicates,
        revenue_duplicate_rows_dropped=round(float(df["duplicate_revenue_dropped"].sum()), 2),
        wow_basis=_wow_basis(weekly, wow, declared, duplicates),
        discount_advice_basis=_discount_advice_basis(loss, pnl, duplicates),
        **period_fields,
    )
