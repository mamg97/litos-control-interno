"""Aggregate the sales register in memory before constructing the public feed."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite


SALES_HEADERS = [
    "Ejercicio", "Factura", "Fecha de emisión", "Base (€)", "IVA (€)",
    "Recargo (€)", "Total (€)", "Estado",
]
MONEY = ("baseCents", "vatCents", "surchargeCents", "totalCents")
PUBLIC_KEYS = {"year", "quarter", "count", *MONEY}


def _integer(value):
    return type(value) in (int, float) and isfinite(value) and value == int(value)


def aggregate_billing(rows: list) -> list[dict]:
    if not rows or rows[0] != SALES_HEADERS:
        raise RuntimeError("Unexpected sales register header")
    seen = set()
    totals = {}
    for row in rows[1:]:
        if not any(v not in ("", None) for v in row):
            continue
        if len(row) != len(SALES_HEADERS):
            raise RuntimeError("Incomplete sales row")
        year, ref, serial, *values, status = row
        if not (_integer(year) and 2000 <= year <= 2100 and _integer(ref) and ref > 0):
            raise RuntimeError("Invalid invoice key")
        if (year, ref) in seen:
            raise RuntimeError("Repeated invoice in sales register")
        seen.add((year, ref))
        if status == "Pendiente" and all(v in ("", None) for v in values):
            continue
        if status != "Registrada" or not _integer(serial) or not 1 <= serial <= 100000:
            raise RuntimeError("Unverified invoice or invalid date")
        issued = date(1899, 12, 30) + timedelta(days=int(serial))
        if issued.year != year:
            raise RuntimeError("Invoice outside its fiscal year")
        if not all(type(v) in (int, float) and isfinite(v) for v in values):
            raise RuntimeError("Invalid sales amount")
        amounts = [Decimal(str(v)) for v in values]
        if sum(amounts[:3]) != amounts[3]:
            raise RuntimeError("Invoice components do not reconcile")
        # Quarter zero is the whole year. Round once per period as in the book.
        for quarter in (0, (issued.month - 1) // 3 + 1):
            key = (int(year), quarter)
            group = totals.setdefault(key, dict.fromkeys(MONEY, Decimal(0)))
            group["count"] = group.get("count", 0) + 1
            for name, amount in zip(MONEY, amounts):
                group[name] += amount
    result = []
    for (year, quarter), amounts in sorted(totals.items()):
        cents = {k: int((amounts[k] * 100).quantize(1, rounding=ROUND_HALF_UP)) for k in MONEY}
        result.append(dict(year=year, quarter=quarter, count=amounts["count"], **cents))
    validate_billing(result)
    return result


def validate_billing(periods: list) -> None:
    """Only numeric period totals are publishable, never individual invoice fields."""
    if not isinstance(periods, list):
        raise RuntimeError("Invalid public billing data")
    by_period = {}
    for p in periods:
        if (not isinstance(p, dict) or set(p) != PUBLIC_KEYS
                or not all(type(v) is int for v in p.values())
                or not 2000 <= p["year"] <= 2100 or not 0 <= p["quarter"] <= 4
                or p["count"] < 1 or (p["year"], p["quarter"]) in by_period):
            raise RuntimeError("Unsafe or duplicate billing period")
        if abs(sum(p[k] for k in MONEY[:3]) - p["totalCents"]) > 1:
            raise RuntimeError("Inconsistent billing components")
        by_period[p["year"], p["quarter"]] = p
    for year in {key[0] for key in by_period}:
        annual = by_period.get((year, 0))
        quarters = [p for p in periods if p["year"] == year and p["quarter"]]
        if not annual or sum(p["count"] for p in quarters) != annual["count"]:
            raise RuntimeError("Inconsistent invoice count")
        for key in MONEY:
            if abs(sum(p[key] for p in quarters) - annual[key]) > len(quarters) // 2:
                raise RuntimeError("Inconsistent annual billing")
