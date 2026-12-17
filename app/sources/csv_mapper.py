"""Heurystyczny mapper kolumn CSV klienta -> schemat EcommerceOrder.

Klienci przysyłają eksporty z Allegro, Shoper, WooCommerce, Baselinker, PrestaShop,
Excela "po swojemu". Zamiast wymagać idealnego CSV, mapujemy nagłówki po aliasach
(PL/EN), normalizujemy liczby w formacie polskim ("1 299,00 zł") i dopełniamy
brakujące kolumny (profit = revenue - cost, status = completed, category = "Inne").

Mapper NIGDY nie rzuca na brakujących kolumnach opcjonalnych — tylko na braku
minimum: identyfikator zamówienia (lub możliwość jego wygenerowania), data, przychód.
"""
from __future__ import annotations

import csv
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

# kanoniczna kolumna -> lista aliasów (po normalizacji: lowercase, bez ogonków, bez spacji/_/-)
ALIASES: dict[str, list[str]] = {
    "order_id": ["orderid", "id", "orderno", "ordernumber", "nrzamowienia", "numerzamowienia", "zamowienie",
                 "idzamowienia", "numer", "nr", "transactionid", "idtransakcji", "invoice", "faktura", "nrfaktury"],
    "date": ["date", "orderdate", "data", "datazamowienia", "datasprzedazy", "datazakupu", "created", "createdat",
             "datautworzenia", "purchasedate", "datatransakcji", "czas", "time", "timestamp"],
    "product": ["product", "produkt", "nazwaproduktu", "productname", "item", "itemname", "nazwa", "towar",
                "title", "tytul", "sku", "nazwatowaru", "oferta", "offer"],
    "category": ["category", "kategoria", "productcategory", "kategoriaproduktu", "grupa", "group", "typ", "type",
                 "dzial", "branza"],
    "quantity": ["quantity", "qty", "ilosc", "liczba", "sztuk", "szt", "units", "count", "iloscsztuk"],
    "revenue": ["revenue", "przychod", "total", "amount", "kwota", "wartosc", "wartoscbrutto", "cenabrutto",
                "brutto", "kwotabrutto", "sales", "sprzedaz", "cena", "price", "ordertotal", "totalprice",
                "wartosczamowienia", "kwotazamowienia", "razem", "sum", "suma", "netto", "kwotanetto", "wartoscnetto"],
    "cost": ["cost", "koszt", "cogs", "kosztzakupu", "cenazakupu", "purchaseprice", "unitcost", "kosztwlasny",
             "kosztjednostkowy", "buyprice", "zakup"],
    "profit": ["profit", "zysk", "marza", "margin", "marzakwotowa", "dochod", "grossprofit", "zyskbrutto"],
    "discount": ["discount", "rabat", "znizka", "upust", "discountpct", "rabatproc", "promocja", "kupon", "coupon"],
    "status": ["status", "orderstatus", "statuszamowienia", "stan", "state", "paymentstatus", "statusplatnosci"],
}

STATUS_MAP: dict[str, str] = {
    # completed
    "completed": "completed", "complete": "completed", "zrealizowane": "completed", "zrealizowano": "completed",
    "done": "completed", "paid": "completed", "oplacone": "completed", "zaplacone": "completed", "wyslane": "completed",
    "shipped": "completed", "delivered": "completed", "dostarczone": "completed", "ok": "completed",
    "finished": "completed", "zakonczone": "completed", "success": "completed",
    # refunded
    "refunded": "refunded", "refund": "refunded", "zwrot": "refunded", "zwrocone": "refunded", "zwrocono": "refunded",
    "returned": "refunded", "reklamacja": "refunded",
    # cancelled
    "cancelled": "cancelled", "canceled": "cancelled", "anulowane": "cancelled", "anulowano": "cancelled",
    "cancel": "cancelled", "odrzucone": "cancelled", "failed": "cancelled",
    # pending
    "pending": "pending", "oczekujace": "pending", "oczekuje": "pending", "wtrakcie": "pending", "processing": "pending",
    "new": "pending", "nowe": "pending", "unpaid": "pending", "nieoplacone": "pending", "open": "pending",
}


#: Wzorce kompilowane raz. Przy 100k wierszy x kilka kolumn `re.sub` z golym
#: stringiem robi setki tysiecy wejsc do cache'u modulu `re` — to bylo widoczne
#: w profilu jako ~0.9 s czystego narzutu.
_NORM_RE = re.compile(r"[^a-z0-9]")

#: Zwykla liczba dziesietna bez smieci i bez przecinka (grupy: czesc calkowita, ulamek). Dla takiego napisu
#: `float()` daje dokladnie ten sam wynik co pelna sciezka, wiec mozna ominac reszte regexow — z jednym
#: wyjatkiem: "1.299" (1-3 cyfry + kropka + dokladnie 3 cyfry) jest niejednoznaczne (kropka tysieczna czy
#: dziesietna?) i idzie pelna sciezka, zeby dostalo flage.
_PLAIN_NUM_RE = re.compile(r"-?(\d+)(?:\.(\d+))?")

#: Wartosci tekstowe traktowane jak brak liczby.
_NUM_NULLS = frozenset({"nan", "none", "null", "-"})

_WS = "[ \t\u00a0\u202f\u2009]"
#: Dozwolone "ozdobniki" wokol liczby: waluty, jednostki, procent. Cokolwiek innego (np. litery miedzy cyframi)
#: = napis niejednoznaczny -> None, zamiast cichego sklejenia cyfr w inna liczbe.
_AFFIX_ITEM = r"(?:z[łl]|pln|eur|usd|gbp|chf|czk|brutto|netto|szt|sztuk|pcs|[$€£¥%])\.?"
_AFFIX = rf"(?:{_AFFIX_ITEM}{_WS}*)*"
_AFFIX_ONLY_RE = re.compile(rf"{_WS}*{_AFFIX}", re.IGNORECASE)
#: Liczba z opcjonalnym znakiem, ozdobnikami po obu stronach. Czesc `num` zaczyna sie cyfra (albo `.`/`,` i cyfra) i
#: pochlania takze koncowe biale znaki, wiec miedzy nia a `_AFFIX` nie ma drugiego `{_WS}*` (nakladajace sie
#: kwantyfikatory dawaly czas kwadratowy, ReDoS). `_digits_to_float` obcina brzegowe spacje i waliduje grupowanie.
_CORE_RE = re.compile(
    rf"(?P<sign>[-+])?{_WS}*{_AFFIX}(?P<num>[.,]?[0-9][0-9.,\u00a0\u202f\u2009 \t]*){_AFFIX}",
    re.IGNORECASE,
)
#: Komorka dluzsza niz to (po strip) nie jest liczba: `(None, FLAG_INVALID)` przed jakimkolwiek regexem.
MAX_NUMBER_CELL_CHARS = 64
_SCI_RE = re.compile(r"[-+]?(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)[eE][-+]?[0-9]+")
_THOUSANDS_RE = {
    sep: re.compile(rf"[0-9]{{1,3}}(?:{re.escape(sep)}[0-9]{{3}})+") for sep in (",", ".", " ")
}

#: Flagi zwracane przez `parse_number` obok wartosci.
FLAG_INVALID = "invalid"          # nie da sie odczytac jednoznacznie -> wartosc None
FLAG_AMBIGUOUS = "ambiguous"      # "1,299" / "1.299": odczytano jako dziesietne (konwencja PL), ale moze to byc tysiac
FLAG_DOT_THOUSANDS = "dot_thousands"   # "1.234.567": kropki jako separator tysiecy


def _split_accounting(s: str) -> tuple[str, str] | None:
    """`(wnetrze) ogon` -> (wnetrze, ogon) bez regexu (jeden nawias otwierajacy na poczatku, jeden zamykajacy)."""
    if not s.startswith("(") or s.count("(") != 1 or s.count(")") != 1:
        return None
    close = s.index(")")
    return s[1:close].strip(), s[close + 1:].strip()


def _norm(s: str) -> str:
    # "ł" nie rozkłada się w NFKD i ginął przy kodowaniu do ASCII ("Wysłane" -> "wysane", "Nieopłacone" -> "nieopacone")
    s = str(s).replace("ł", "l").replace("Ł", "L")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return _NORM_RE.sub("", s.lower())


def _digits_to_float(num: str) -> tuple[float | None, str | None]:
    """Cyfry z separatorami (`num` bez znaku i walut) -> (wartosc, flaga). Zasada: albo jednoznacznie, albo None."""
    num = re.sub(f"{_WS}", " ", num).strip(" ")
    has_dot, has_comma = "." in num, "," in num
    flag: str | None = None
    if has_dot and has_comma:
        dec = "." if num.rfind(".") > num.rfind(",") else ","
        thou = "," if dec == "." else "."
        if num.count(dec) != 1:
            return None, FLAG_INVALID
        int_part, frac = num.split(dec)
        if thou in frac or " " in frac:
            return None, FLAG_INVALID
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        if num.count(sep) == 1:
            int_part, frac = num.split(sep)
            # dokladnie 3 cyfry po separatorze i 1-3 niezerowe cyfry przed: tysiac czy ulamek?
            if len(frac) == 3 and " " not in int_part and 1 <= len(int_part) <= 3 and int_part[0] != "0":
                flag = FLAG_AMBIGUOUS
        else:
            # powtorzony ten sam separator nie moze byc dziesietnym -> grupy tysiecy
            int_part, frac = num, ""
            flag = FLAG_DOT_THOUSANDS if sep == "." else None
    else:
        int_part, frac = num, ""
    if not frac.isascii() or not (frac == "" or frac.isdigit()):
        return None, FLAG_INVALID
    # czesc calkowita: same cyfry albo poprawnie pogrupowane tysiace (jeden rodzaj separatora)
    if int_part and not int_part.isdigit():
        kinds = {c for c in int_part if not c.isdigit()}
        if len(kinds) != 1 or not _THOUSANDS_RE[next(iter(kinds))].fullmatch(int_part):
            return None, FLAG_INVALID
        int_part = re.sub(r"\D", "", int_part)
    if not int_part and not frac:
        return None, FLAG_INVALID
    return float(f"{int_part or '0'}.{frac or '0'}"), flag


def parse_number(v: Any) -> tuple[float | None, str | None]:
    """Jedyne zrodlo prawdy parsowania liczb: (wartosc, flaga). Wartosc jest skonczona albo None.

    Obsluguje: "1 299,00 zł", "1.299,00", "1,299.00", "(100)" (ksiegowy -> -100), "\u2212100", "1.2E+06", "1e5".
    Co jest niejednoznaczne (smieci miedzy cyframi, podwojny znak, zle pogrupowane tysiace) -> `None` +
    `FLAG_INVALID`; nigdy zmiana znaku ani rzedu wielkosci. Brak wartosci ("", "nan", "-") -> `(None, None)`.
    """
    if v is None:
        return None, None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(v, float) and pd.isna(v):
            return None, None
        f = float(v)
        return (f, None) if math.isfinite(f) else (None, FLAG_INVALID)
    s = str(v).strip()
    if not s or s.lower() in _NUM_NULLS:
        return None, None
    if len(s) > MAX_NUMBER_CELL_CHARS:
        return None, FLAG_INVALID  # twardy limit przed regexami: jedna komorka nie moze zajac watku
    m = _PLAIN_NUM_RE.fullmatch(s)
    if m and not (m.group(2) and len(m.group(2)) == 3 and len(m.group(1)) <= 3 and m.group(1)[0] != "0"):
        return float(s), None
    s = s.replace("\u2212", "-")
    if _SCI_RE.fullmatch(s):
        f = float(s.replace(",", "."))
        return (f, None) if math.isfinite(f) else (None, FLAG_INVALID)
    negative = False
    if "(" in s or ")" in s:
        acc = _split_accounting(s)
        # nawias tylko jako opakowanie calej liczby (+ ewentualna waluta za nawiasem), bez wlasnego znaku w srodku
        if acc is None or re.search(r"[-+]", acc[0]) or not _AFFIX_ONLY_RE.fullmatch(acc[1]):
            return None, FLAG_INVALID
        negative, s = True, f"{acc[0]} {acc[1]}"
    core = _CORE_RE.fullmatch(s.strip())
    if not core:
        return None, FLAG_INVALID
    value, flag = _digits_to_float(core.group("num"))
    if value is None:
        return None, FLAG_INVALID
    if core.group("sign") == "-":
        if negative:
            return None, FLAG_INVALID
        negative = True
    return (-value if negative else value), flag


def _to_number(v: Any) -> float | None:
    """'1 299,00 zł' -> 1299.0 ; '12.5%' -> 12.5 ; '(100)' -> -100.0 ; '' -> None.

    Wersja skalarna. Pipeline uzywa `to_number_series()`; ta funkcja zostaje jako
    **referencja poprawnosci** — test rownowaznosci porownuje z nia wynik wektorowy.
    """
    return parse_number(v)[0]


def to_number_series_ex(col: pd.Series) -> tuple[pd.Series, dict[str, int], dict[str, str]]:
    """Jak `to_number_series`, ale zwraca tez liczniki flag (`FLAG_*` -> liczba wierszy) i po jednym przykladzie.

    Napis parsowany jest raz na unikalna wartosc (eksporty maja mnostwo powtorzen kwot), a wynik
    rozprowadzany przez `Series.map(dict)` w C.
    """
    if pd.api.types.is_numeric_dtype(col):
        num = pd.to_numeric(col, errors="coerce").astype("float64")
        bad = ~np.isfinite(num) & num.notna()
        if bad.any():
            num = num.mask(bad)
        return num, ({FLAG_INVALID: int(bad.sum())} if bad.any() else {}), {}
    uniq = pd.unique(col.dropna())
    parsed = {u: parse_number(u) for u in uniq}
    values = col.map({u: r[0] for u, r in parsed.items()}).astype("float64")
    flags: dict[str, int] = {}
    examples: dict[str, str] = {}
    flagged = {u: r[1] for u, r in parsed.items() if r[1]}
    if flagged:
        counts = col.map(flagged).value_counts()
        flags = {str(k): int(n) for k, n in counts.items()}
        for value, flag in flagged.items():
            examples.setdefault(str(flag), str(value).strip()[:24])
    return values, flags, examples


def to_number_series(col: pd.Series) -> pd.Series:
    """Konwersja calej kolumny na liczby, z wynikiem identycznym jak `_to_number`.

    Uwaga do przyszlych zmian: akcesor `.str` **nie jest** tu szybszy od `.map()`.
    Na tym dtype pandas i tak wchodzi w petle Pythona per komorka
    (`_str_map_str_or_object`), wiec lancuch `.str.replace().str.contains()...`
    zamienia jedno przejscie na kilkanascie. Zmierzone: taki "wektorowy" wariant
    byl ~1.7x wolniejszy od `.map()`. Szybkosc bierze sie z taniego `_to_number`
    i parsowania raz na unikalna wartosc, nie z akcesorow.
    """
    return to_number_series_ex(col)[0]


def normalize_status_series(col: pd.Series) -> pd.Series:
    """`_norm` + `STATUS_MAP` dla kolumny statusu, liczone raz na unikalna wartosc.

    Status ma znikoma licznosc zbioru wartosci — w eksporcie na 92k wierszy
    wystepuje kilka roznych napisow. Liczenie `_norm` (unicodedata + regex) na
    kazdy wiersz bylo czysta strata: wynik i tak powtarzal sie tysiace razy.
    """
    filled = col.fillna("completed")
    lookup = {v: STATUS_MAP.get(_norm(v), "completed") for v in pd.unique(filled)}
    return filled.map(lookup).astype(object)


def status_recognized_series(col: pd.Series) -> pd.Series:
    """True tam, gdzie surowy status jest w `STATUS_MAP`; pusta komorka i nieznany napis -> False.

    `normalize_status_series` zostaje bez zmian (nieznane -> "completed"); `map_dataframe` uzywa tej maski,
    zeby nierozpoznanego statusu NIE liczyc jako zrealizowanego (status "unknown", poza wynikiem).
    """
    values = col.where(col.notna(), None)
    lookup = {v: v is not None and _norm(str(v)) in STATUS_MAP for v in pd.unique(values)}
    return pd.Series([lookup[v] for v in values], index=col.index, dtype=bool)


#: Formaty dat probowane jawnie, w kolejnosci czestosci w eksportach klientow.
#: Jawny format omija heurystyke `dayfirst`, ktora przy datach ISO generowala
#: UserWarning przy kazdym uruchomieniu i mogla rozjechac dzien z miesiacem.
_DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%Y-%m-%d %H:%M:%S",
    "%d.%m.%Y %H:%M",
)


def parse_dates_ex(col: pd.Series) -> tuple[pd.Series, dict[str, int]]:
    """Parsuje kolumne daty PER KOMORKA jawnym formatem; heurystyka tylko jako ostatnia deska.

    Kazdy niepusty wiersz dostaje pierwszy format z `_DATE_FORMATS`, ktory go pokrywa.
    Dzieki temu kolumna z MIESZANYMI formatami (np. ISO + natywna data Excela + `DD.MM.YYYY`)
    nie jest czytana jedna kolejnoscia dzien/miesiac dla calosci — to dawniej cicho
    przestawialo dzien z miesiacem w wierszach o dniu <= 12 (finding B1). Jawny format jest
    jednoznaczny, wiec dla wiersza nim sparsowanego zamiana d/m nie zachodzi.

    Dopiero wiersze, ktorych zaden jawny format nie pokryl, przechodza stara sciezka
    `dayfirst=True, format="mixed"` — zeby nie odrzucic pliku, ktory wczesniej przechodzil
    (tam heurystyka pandas nadal moze przestawic d/m, dlatego liczymy to osobno).

    Zwraca `(serie dat, info)`, gdzie `info` to liczniki:
      - `"formats"`: ile roznych jawnych formatow faktycznie cos pokrylo (>1 == mieszane),
      - `"fallback"`: ile wierszy odczytala dopiero heurystyka (tam grozi zamiana d/m).
    `map_dataframe` zamienia te liczniki na ostrzezenie dla klienta.
    """
    s = col.astype("string").str.strip()
    non_empty = s.notna() & s.ne("")
    target = int(non_empty.sum())

    result = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    info = {"formats": 0, "fallback": 0}
    if not target:
        return result, info

    # Material jeszcze nieprzypisany zadnemu formatowi. Pojedynczy format = jedna iteracja
    # (pokrywa wszystko, `remaining` pustieje, petla konczy sie) — ten sam koszt co dotychczas.
    remaining = non_empty.copy()
    for fmt in _DATE_FORMATS:
        if not remaining.any():
            break
        parsed = pd.to_datetime(s, errors="coerce", format=fmt)
        hit = parsed.notna() & remaining
        if hit.any():
            result = result.mask(hit, parsed)
            remaining &= ~hit
            info["formats"] += 1

    # Wiersze, ktorych zaden jawny format nie objal — stara sciezka heurystyczna (jak dotychczas).
    if remaining.any():
        fb = pd.to_datetime(s.where(remaining), errors="coerce", dayfirst=True, format="mixed")
        hit = fb.notna()
        if hit.any():
            result = result.mask(hit, fb)
            info["fallback"] = int(hit.sum())

    return result, info


def parse_dates(col: pd.Series) -> pd.Series:
    """Cienka nakladka na `parse_dates_ex` zwracajaca sama serie (zgodnosc wsteczna)."""
    return parse_dates_ex(col)[0]


@dataclass
class MappingReport:
    mapping: dict[str, str] = field(default_factory=dict)      # canonical -> original header
    unmapped_columns: list[str] = field(default_factory=list)
    generated: list[str] = field(default_factory=list)          # kolumny dopełnione heurystyką
    warnings: list[str] = field(default_factory=list)
    rows_in: int = 0
    rows_out: int = 0
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def detect_mapping(columns: list[str]) -> tuple[dict[str, str], list[str]]:
    """Zwraca (canonical -> original, nieużyte oryginalne kolumny)."""
    normalized = {c: _norm(c) for c in columns}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    # 1) dopasowanie dokładne po aliasie (priorytet wg kolejności aliasów)
    for canon, aliases in ALIASES.items():
        for alias in aliases:
            hit = next((c for c, n in normalized.items() if n == alias and c not in used), None)
            if hit:
                mapping[canon] = hit
                used.add(hit)
                break
    # 2) dopasowanie częściowe (alias zawarty w nagłówku), tylko dla jeszcze nieprzypisanych
    for canon, aliases in ALIASES.items():
        if canon in mapping:
            continue
        for alias in aliases:
            if len(alias) < 4:
                continue
            hit = next((c for c, n in normalized.items() if alias in n and c not in used), None)
            if hit:
                mapping[canon] = hit
                used.add(hit)
                break
    return mapping, [c for c in columns if c not in used]


#: Opcjonalne kolumny potwierdzajace zakres eksportu (tylko te pelne nazwy, daty ISO RRRR-MM-DD).
EXPORT_COLUMNS: tuple[str, str] = ("export_start", "export_end")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _iso_date(value: Any) -> date | None:
    text = "" if value is None or (isinstance(value, float) and math.isnan(value)) else str(value).strip()
    if not _ISO_DATE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def export_coverage_from_columns(raw: pd.DataFrame, rows_in: int, out: pd.DataFrame) -> tuple[date | None, date | None, str | None]:
    """Potwierdzony zakres eksportu z kolumn `export_start`/`export_end`: (od, do, powod odmowy).

    Potwierdzenie tylko gdy obie kolumny sa w pliku, kazdy wiersz ma te same poprawne daty ISO, od <= do,
    zaden wiersz nie zostal pominiety (takze wiersz sumy albo pusty) i wszystkie daty sprzedazy leza w zakresie. Brak kolumn = (None, None, None)."""
    present = [c for c in EXPORT_COLUMNS if c in raw.columns]
    if not present:
        return None, None, None
    if len(present) < 2:
        return None, None, f"brak kolumny {'export_end' if present == ['export_start'] else 'export_start'}"
    if len(out) != rows_in:
        return None, None, f"{rows_in - len(out)} wierszy pominiętych przy imporcie"
    starts = {_iso_date(v) for v in raw["export_start"]}
    ends = {_iso_date(v) for v in raw["export_end"]}
    if None in starts or None in ends:
        return None, None, "puste albo nieczytelne daty (wymagany format RRRR-MM-DD)"
    if len(starts) != 1 or len(ends) != 1:
        return None, None, "różne daty w wierszach"
    start, end = starts.pop(), ends.pop()
    if start > end:
        return None, None, "początek po końcu"
    if len(out) and (min(out["date"]) < start or max(out["date"]) > end):
        return None, None, "daty sprzedaży poza zakresem"
    return start, end, None


#: Statusy, ktorych kwoty wchodza do wyniku (jak `REVENUE_STATUSES` w `app.transforms.ecommerce_transform`).
RESULT_STATUSES: frozenset[str] = frozenset({"completed", "pending"})


class AmbiguousImportError(ValueError):
    """Pliku nie da sie odczytac jednoznacznie (np. powtorzone numery zamowien). Komunikat bez identyfikatorow."""


def map_dataframe(df: pd.DataFrame) -> tuple[pd.DataFrame, MappingReport]:
    report = MappingReport(rows_in=int(len(df)))
    # wlasny indeks 0..n-1: maski liczone przed pominieciem wierszy wybieraja potem wiersze po etykiecie,
    # a powtorzone etykiety z indeksu wywolujacego (np. sklejone ramki) zwielokrotnilyby wiersze
    df = df.reset_index(drop=True)
    df.columns = [str(c).strip() for c in df.columns]
    export_raw = df[[c for c in EXPORT_COLUMNS if c in df.columns]].copy()
    mapping, unmapped = detect_mapping([c for c in df.columns if c not in EXPORT_COLUMNS])
    report.mapping, report.unmapped_columns = mapping, unmapped

    out = pd.DataFrame(index=df.index)
    for canon, orig in mapping.items():
        out[canon] = df[orig]

    # --- minimum: revenue + date ---
    if "revenue" not in out.columns:
        raise ValueError(f"Nie znaleziono kolumny przychodu. Nagłówki: {list(df.columns)}")
    if "date" not in out.columns:
        raise ValueError(f"Nie znaleziono kolumny daty. Nagłówki: {list(df.columns)}")

    # --- liczby ---
    for col in ("revenue", "cost", "profit", "discount", "quantity"):
        if col in out.columns:
            out[col], flags, examples = to_number_series_ex(out[col])
            where = f"w kolumnie „{mapping[col]}” ({col})"
            if flags.get(FLAG_INVALID):
                report.warnings.append(
                    f"{flags[FLAG_INVALID]} wartości {where} nie da się jednoznacznie "
                    "odczytać jako liczby — potraktowano jako brak wartości.")
            if flags.get(FLAG_AMBIGUOUS):
                report.warnings.append(
                    f"{flags[FLAG_AMBIGUOUS]} wartości {where} ma format niejednoznaczny "
                    f"(np. „{examples[FLAG_AMBIGUOUS]}”: separator tysięcy czy ułamka?) — odczytano jako ułamek "
                    "dziesiętny; jeśli to tysiące, wyeksportuj plik z kwotami bez separatora tysięcy.")
            if flags.get(FLAG_DOT_THOUSANDS):
                report.warnings.append(
                    f"{flags[FLAG_DOT_THOUSANDS]} wartości {where} ma kropkę jako separator tysięcy "
                    f"(np. „{examples[FLAG_DOT_THOUSANDS]}”) — format niejednoznaczny w eksportach angielskich; "
                    "odczytano jako liczbę całkowitą z grupami tysięcy.")

    # --- dopełnienia ---
    # kolumna numeru jest w pliku: pusta komorka (takze sama spacja) to niejasny wiersz, nie "nan" ani "".
    # Maska liczona przed zamiana na tekst; sprawdzana dopiero na wierszach przyjetych do importu (nizej),
    # zeby wiersz sumy albo pusty wiersz z eksportu, pomijany za brak daty lub przychodu, nie odrzucal pliku.
    blank_id = pd.Series(False, index=out.index)
    if "order_id" not in out.columns:
        out["order_id"] = [f"ROW-{i+1:05d}" for i in range(len(out))]
        report.generated.append("order_id")
    else:
        blank_id = out["order_id"].isna() | out["order_id"].map(lambda v: isinstance(v, str) and not v.strip())
    out["order_id"] = out["order_id"].astype(str).str.strip()

    if "quantity" not in out.columns:
        out["quantity"] = 1
        report.generated.append("quantity")
    out["quantity"] = out["quantity"].fillna(1).clip(lower=1).astype(int)

    if "product" not in out.columns:
        out["product"] = "Produkt"
        report.generated.append("product")
    if "category" not in out.columns:
        out["category"] = "Inne"
        report.generated.append("category")
    out["product"] = out["product"].fillna("Produkt").astype(str).str.strip()
    out["category"] = out["category"].fillna("Inne").astype(str).str.strip().replace("", "Inne")

    # Pochodzenie kosztu i zysku PER WIERSZ: brak danych != jawne zero != koszt odzyskany z zysku zrodlowego.
    # Wiersz bez kosztu i bez zysku zostaje z pustym kosztem i zyskiem (None -> NULL w DuckDB), nie z zerem:
    # raport pokazuje wtedy zysk i marze jako n/d.
    none = pd.Series(False, index=out.index)
    cost_given = out["cost"].notna() if "cost" in out.columns else none
    profit_given = out["profit"].notna() if "profit" in out.columns else none
    recovered = ~cost_given & profit_given
    out["cost_origin"] = "missing"
    out.loc[cost_given, "cost_origin"] = "source"
    if "cost" in out.columns:
        out.loc[cost_given & out["cost"].eq(0), "cost_origin"] = "explicit_zero"
    out.loc[recovered, "cost_origin"] = "derived_from_profit"
    out["profit_origin"] = "missing"
    out.loc[profit_given, "profit_origin"] = "source"
    out.loc[~profit_given & cost_given, "profit_origin"] = "derived"

    if "cost" not in out.columns:
        out["cost"] = float("nan")
        report.generated.append("cost (= revenue - profit)" if "profit" in out.columns else "cost (brak danych)")
    if "profit" not in out.columns:
        out["profit"] = float("nan")
        if "cost" in mapping:
            report.generated.append("profit (= revenue - cost)")
    # pusta komorka kosztu przy podanym zysku: koszt odzyskany z zysku zrodlowego; odwrotnie zysk z kosztu
    out.loc[recovered, "cost"] = out.loc[recovered, "revenue"] - out.loc[recovered, "profit"]
    derived_profit = ~profit_given & cost_given
    out.loc[derived_profit, "profit"] = out.loc[derived_profit, "revenue"] - out.loc[derived_profit, "cost"]

    if "discount" not in out.columns:
        out["discount"] = 0.0
        report.generated.append("discount (=0)")
    out["discount"] = out["discount"].fillna(0.0)
    out.loc[out["discount"] > 1, "discount"] = out.loc[out["discount"] > 1, "discount"] / 100.0
    out["discount"] = out["discount"].clip(0, 1)

    out["status_origin"] = "source"
    if "status" not in out.columns:
        out["status"] = "completed"
        out["status_origin"] = "generated"
        report.generated.append("status (brak w pliku: bez statusu, niepotwierdzone)")
        report.warnings.append(
            "Brak kolumny statusu — wiersze w wyniku jako niepotwierdzone (bez statusu), nie jako zrealizowane; "
            "bez porównań tydzień do tygodnia.")
        out["status"] = normalize_status_series(out["status"])
    else:
        recognized = status_recognized_series(out["status"])
        out["status"] = normalize_status_series(out["status"])
        # nierozpoznany (albo pusty) status NIE jest zrealizowanym: poza wynikiem, liczony osobno;
        # ostrzezenie liczone nizej, po pominieciu wierszy bez daty i przychodu
        out.loc[~recognized, "status"] = "unknown"

    # --- daty ---
    parsed_dates, date_info = parse_dates_ex(out["date"])
    out["date"] = parsed_dates.dt.date
    # B1: mieszane formaty w jednej kolumnie (albo odczyt heurystyczny) = ryzyko cichej
    # zamiany dnia z miesiacem. Ostrzegamy zawsze, gdy kolumna nie jest jednym formatem —
    # nawet jesli odczyt per-komorka trafil poprawnie — zeby klient poprawil eksport.
    if date_info["formats"] > 1 or date_info["fallback"]:
        report.warnings.append(
            "Kolumna daty zawiera mieszane formaty — sprawdź, czy dzień i miesiąc nie "
            "zostały zamienione; użyj jednego formatu daty w całej kolumnie.")
    bad_dates = int(out["date"].isna().sum())
    if bad_dates:
        report.warnings.append(f"{bad_dates} wierszy z nieczytelną datą — pominięte.")
        out = out[out["date"].notna()]

    bad_rev = int(out["revenue"].isna().sum())
    if bad_rev:
        report.warnings.append(f"{bad_rev} wierszy bez przychodu — pominięte.")
        out = out[out["revenue"].notna()]
    # Ujemny przychod = korekta/zwrot (np. faktura korygujaca). Zostaje w rekordach — inaczej suma
    # przychodu zawyzalaby wynik bez sladu — i jest zglaszany jawnie.
    neg_rev = int((out["revenue"] < 0).sum())
    if neg_rev:
        report.warnings.append(f"{neg_rev} wierszy z ujemnym przychodem (korekty/zwroty) — uwzględnione")

    # Ostrzezenia o wierszach liczone po pominieciu wierszy bez daty i przychodu (np. wiersz sumy z eksportu).
    unknown = int(out["status"].eq("unknown").sum())
    if unknown:
        report.warnings.append(f"{unknown} wierszy z nierozpoznanym statusem — poza wynikiem, pokazane osobno.")
    # Brak kosztu i zysku tylko w wierszach wyniku (zrealizowane, oczekujace i wiersze pliku bez kolumny statusu):
    # zwrot, anulowane i nierozpoznany status sa poza wynikiem, wiec nie zmieniaja zysku ani marzy.
    no_cost = int((out["cost_origin"].eq("missing") & out["status"].isin(RESULT_STATUSES)).sum())
    if no_cost:
        report.warnings.append(
            f"{no_cost} wierszy wyniku bez kosztu i zysku — koszt i zysk tych wierszy pozostają puste; "
            "zysk i marża wyniku, który je obejmuje, są nieokreślone (n/d).")

    blank = blank_id.loc[out.index]
    if blank.any():
        raise AmbiguousImportError(
            f"{int(blank.sum())} wierszy ma pusty numer zamówienia — nie wiadomo, do którego zamówienia "
            "należą. Plik odrzucony bez zapisu: uzupełnij numery albo usuń kolumnę numeru zamówienia.")

    # Powtorzony numer zamowienia: pozycja jednego zamowienia czy zdublowany wiersz — z pliku nie da sie
    # tego ustalic, a kazdy wybor (pierwszy, ostatni, suma) zmienia wynik. Plik odrzucony przed zapisem.
    dup_rows = out["order_id"].duplicated(keep=False)
    if dup_rows.any():
        raise AmbiguousImportError(
            f"{int(dup_rows.sum())} wierszy ma powtórzony numer zamówienia "
            f"({int(out.loc[dup_rows, 'order_id'].nunique())} numerów) — nie wiadomo, czy to pozycje jednego "
            "zamówienia, czy zdublowane wiersze. Plik odrzucony bez zapisu: wyeksportuj jeden wiersz na zamówienie "
            "albo usuń zdublowane wiersze.")

    start, end, refused = export_coverage_from_columns(export_raw, report.rows_in, out)
    out["export_start"], out["export_end"] = start, end
    if refused:
        report.warnings.append(f"Zakres eksportu niepotwierdzony ({refused}) — bez porównań tydzień do tygodnia.")
    report.rows_out = int(len(out))
    core = ["order_id", "date", "product", "revenue", "cost", "status"]
    report.confidence = round(sum(1 for c in core if c in mapping) / len(core), 2)
    cols = ["order_id", "date", "product", "category", "quantity", "revenue", "cost", "profit", "discount", "status",
            "cost_origin", "profit_origin", "status_origin", "export_start", "export_end"]
    return out[cols].reset_index(drop=True), report


#: Dozwolone kodowania wejścia, w kolejności prób. Bez latin-1, które dekoduje
#: dowolną sekwencję bajtów i przez to nigdy nie sygnalizuje uszkodzonego pliku.
ALLOWED_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "utf-8", "cp1250")

#: Separatory spotykane w eksportach klientow. Ten sam zestaw co w upload_guard.
_SEPARATORS: tuple[str, ...] = (",", ";", "\t")

#: Ile bajtow probki wystarczy do rozpoznania separatora.
_SNIFF_BYTES = 65_536


def _sniff_separator(path: str, encoding: str) -> str:
    """Rozpoznaje separator z poczatku pliku, bez czytania calosci.

    Podnosi UnicodeDecodeError, jesli probka nie dekoduje sie danym kodowaniem —
    dzieki temu petla po kodowaniach w `read_client_csv` dziala jak dotychczas,
    tylko odrzuca zle kodowanie po 64 KiB zamiast po calym pliku.
    """
    with open(path, "rb") as fh:
        sample_bytes = fh.read(_SNIFF_BYTES)
    sample = sample_bytes.decode(encoding)
    # Ostatnia linia probki moze byc ucieta — nie karmimy nia sniffera.
    if "\n" in sample and len(sample_bytes) == _SNIFF_BYTES:
        sample = sample[: sample.rfind("\n")]
    try:
        return csv.Sniffer().sniff(sample, delimiters="".join(_SEPARATORS)).delimiter
    except csv.Error:
        # Sniffer odpuszcza np. przy jednej kolumnie — wybieramy najczestszy
        # kandydat z linii naglowka, a w ostatecznosci przecinek.
        head = sample.split("\n", 1)[0]
        counts = {d: head.count(d) for d in _SEPARATORS}
        best = max(counts, key=lambda k: counts[k])
        return best if counts[best] else ","


def read_client_csv(path: str) -> pd.DataFrame:
    """Odczyt CSV z auto-detekcją separatora (; , tab) i ścisłym dekodowaniem.

    Próbuje wyłącznie UTF-8-SIG, UTF-8 i CP1250. Gdy żadne nie zadziała,
    podnosi UnicodeDecodeError zamiast po cichu podmieniać bajty na U+FFFD:
    plik uszkodzony ma zostać odrzucony, a nie zamieniony w dane wyglądające
    poprawnie.
    """
    last_error: UnicodeDecodeError | None = None
    for enc in ALLOWED_ENCODINGS:
        try:
            sep = _sniff_separator(path, enc)
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
        try:
            # Silnik C zamiast `sep=None` + `engine="python"`: separator jest juz
            # znany z probki, wiec nie ma powodu parsowac calego pliku w Pythonie.
            return pd.read_csv(path, sep=sep, engine="c", encoding=enc, dtype=str)
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
        except pd.errors.ParserError:
            # Nietypowy uklad, ktory silnik C odrzuca — wracamy do starej sciezki,
            # zeby plik dzialajacy wczesniej nadal dzialal.
            return pd.read_csv(path, sep=None, engine="python", encoding=enc, dtype=str)
    if last_error is not None:
        raise last_error
    raise UnicodeDecodeError("utf-8", b"", 0, 1, "nieobsługiwane kodowanie pliku")
