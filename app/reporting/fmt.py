"""Formatowanie liczb w raportach i sanityzacja wartosci nieskonczonych.

PL (domyslnie, bez zmian wzgledem dotychczasowych raportow): `7 255,95` (zwykla spacja jako separator
tysiecy, przecinek dziesietny), procent `99,59 %`. EN: `7,255.95`, procent `99.59%`. Brak "-0,00",
brak `nan`/`inf` w tekscie i w JSON.
"""
from __future__ import annotations

import math
from typing import Any


def missing_label(language: str = "pl") -> str:
    """Brak wartosci: PL `n/d`, EN `n/a`. `None` w kwocie to osobno `—` (nie jest slowem)."""
    return "n/a" if language == "en" else "n/d"


def _fixed(value: float, nd: int, signed: bool = False, language: str = "pl") -> str:
    value = round(value, nd)
    if value == 0:
        value = 0.0
    text = f"{value:+,.{nd}f}" if signed and value != 0 else f"{value:,.{nd}f}"
    if language == "en":
        return text
    return text.replace(",", " ").replace(".", ",")


def pln(x: float | int | None, *, language: str = "pl") -> str:
    """Kwota. PL: `7 255,95`. EN: `7,255.95`. `None` -> `—`; NaN/inf -> `n/d` albo `n/a`."""
    if x is None:
        return "—"
    value = float(x)
    if not math.isfinite(value):
        return missing_label(language)
    return _fixed(value, 2, language=language)


def sanitize_floats(node: Any) -> Any:
    """Rekurencyjnie zamienia NaN/inf na `None` (JSON nie ma tych wartosci; `allow_nan=False` rzuci wyjatek)."""
    if isinstance(node, float):
        return node if math.isfinite(node) else None
    if isinstance(node, dict):
        return {k: sanitize_floats(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [sanitize_floats(v) for v in node]
    return node


def pct(x: float | int | None, nd: int = 1, *, signed: bool = False, language: str = "pl") -> str:
    """Procent. PL: `99,59 %` (przecinek, spacja przed znakiem). EN: `99.59%`. `None`/NaN/inf -> `n/d` albo `n/a`."""
    if x is None or not math.isfinite(float(x)):
        return missing_label(language)
    body = _fixed(float(x), nd, signed, language)
    return f"{body}%" if language == "en" else f"{body} %"


def pp(x: float | int | None, nd: int = 1, *, language: str = "pl") -> str:
    """Punkty procentowe ze znakiem. PL: `+1,2 pp`. EN: `+1.2 pp`. `None`/NaN/inf -> `n/d` albo `n/a`."""
    if x is None or not math.isfinite(float(x)):
        return missing_label(language)
    return f"{_fixed(float(x), nd, True, language)} pp"
