"""Agregacje analityczne E-Commerce: przychód, marża, anomalie stratne, top kategorie."""
from __future__ import annotations

from typing import Any

import pandas as pd

from app.core.models import EcommerceMetrics
from app.reporting.fmt import sanitize_floats
from app.reporting.i18n import messages

# Statusy liczone do przychodu/zysku (refund/cancel wykluczone z P&L, ale raportowane).
REVENUE_STATUSES = {"completed", "pending"}


def detect_anomalies(df: pd.DataFrame, *, language: str = "pl") -> list[dict[str, Any]]:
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
    msg = messages(language)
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
        add(r, "NEGATIVE_PROFIT", msg("note_loss", amount=msg.money(-r["profit"]),
                                      discount=msg.pct(100 * r["discount"], 0)))
    for _, r in df[(df["discount"] >= 0.25) & (df["profit"] >= 0)].iterrows():
        add(r, "DEEP_DISCOUNT", msg("note_discount", discount=msg.pct(100 * r["discount"], 0),
                                    margin=msg.pct(r["margin_pct"])))

    for _cat, g in df.groupby("category"):
        if len(g) < 3:
            continue
        med = g["margin_pct"].median()
        mad = (g["margin_pct"] - med).abs().median() or 1.0
        thr = med - 2 * mad
        for _, r in g[(g["margin_pct"] < thr) & (g["profit"] >= 0)].iterrows():
            add(r, "MARGIN_OUTLIER", msg("note_margin", margin=msg.pct(r["margin_pct"]),
                                         median=msg.pct(med)))

    q1, q3 = df["revenue"].quantile([0.25, 0.75])
    hi = q3 + 1.5 * (q3 - q1)
    for _, r in df[df["revenue"] > hi].iterrows():
        add(r, "REVENUE_OUTLIER", msg("note_revenue", revenue=msg.money(r["revenue"]),
                                      threshold=msg.money(hi)))
    return out


def weekly_breakdown(pnl: pd.DataFrame) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Agregacja per tydzień ISO (pon–nd) + delta ostatni vs poprzedni tydzień.
    Zwraca ([], None) gdy brak dat. `wow` = None, gdy w danych jest mniej niż 2 tygodnie."""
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


def transform_ecommerce(records: list[dict[str, Any]], *, language: str = "pl") -> EcommerceMetrics:
    df = pd.DataFrame(records)
    if df.empty:
        return EcommerceMetrics(
            orders_total=0, orders_completed=0, orders_refunded=0, orders_cancelled=0,
            revenue_total=0.0, cost_total=0.0, profit_total=0.0, margin_pct=None, avg_order_value=None,
            avg_discount_pct=0.0, loss_orders=[], loss_orders_count=0, loss_orders_total=0.0,
            top_categories=[], top_products=[], anomalies=[], weekly=[], wow=None,
        )
    df["status"] = df["status"].str.lower()
    pnl = df[df["status"].isin(REVENUE_STATUSES)].copy()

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

    weekly, wow = weekly_breakdown(pnl)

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
        anomalies=sanitize_floats(detect_anomalies(pnl, language=language)),
        weekly=sanitize_floats(weekly),
        wow=sanitize_floats(wow),
    )
