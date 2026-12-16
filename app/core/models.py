"""Modele domenowe Pydantic: żądania, wyniki runu, struktury CS2 i E-Commerce."""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PipelineName = Literal["cs2_demo", "ecommerce_demo", "uksc_evidence"]


class DataStatus(str, Enum):
    LIVE_DATA = "LIVE_DATA"
    MOCK_DATA = "MOCK_DATA"
    BLOCKED_MISSING_SECRET = "BLOCKED_MISSING_SECRET"  # noqa: S105  nazwa statusu, nie sekret


class RunStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"


# ---------------------------------------------------------------------------
# API: żądania / odpowiedzi
# ---------------------------------------------------------------------------
#: Granice okresu raportu (`period_from`/`period_to`) wspolne dla selfhost `POST /run`, v1 `POST .../jobs` i MCP
#: `start_run`: nie wczesniej niz 2000-01-01, nie dluzej niz 400 dni liczac oba konce.
PERIOD_MIN_DATE = date(2000, 1, 1)
PERIOD_MAX_DAYS = 400


def check_period_date(value: date | None) -> date | None:
    """Pojedyncza granica okresu: nie wczesniej niz `PERIOD_MIN_DATE` (walidator pola)."""
    if value is not None and value < PERIOD_MIN_DATE:
        raise ValueError(f"date must not be earlier than {PERIOD_MIN_DATE.isoformat()}")
    return value


def check_period_range(start: date | None, end: date | None) -> None:
    """Kolejnosc i dlugosc zakresu (walidator `period_to`, gdy obie granice sa podane)."""
    if start is None or end is None:
        return
    if end < start:
        raise ValueError("period_to must not be earlier than period_from")
    if (end - start).days + 1 > PERIOD_MAX_DAYS:
        raise ValueError(f"the period must not be longer than {PERIOD_MAX_DAYS} days")


class RunRequest(BaseModel):
    pipeline: PipelineName = Field(..., description="Nazwa pipeline'u do uruchomienia")
    force_mock: bool = Field(default=False, description="Wymuś fixtures nawet gdy sekret istnieje")
    notify: bool = Field(default=False, description="Wyślij podsumowanie na Discord (jeśli webhook skonfigurowany)")
    upload_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{32}$",
        description="Identyfikator pliku z POST /upload — ma priorytet nad API i fixtures; wynik = LIVE_DATA",
    )
    source_path: str | None = Field(
        default=None,
        description="Zaawansowane: ścieżka lokalna wewnątrz katalogu uploads/ (np. paczka UKSC). "
                    "Dla plików z POST /upload użyj upload_id. Wykluczone z upload_id.",
    )
    client_name: str | None = Field(default=None, description="Nazwa klienta do nagłówka raportu")
    language: str = Field(default="pl", description="Język raportu (locale organizacji); 'pl' lub 'en'")
    period_from: date | None = Field(
        default=None, description="First day of the requested period (inclusive, not before 2000-01-01); "
                                  "ecommerce_demo counts only orders dated on or after it. Null = no lower bound")
    period_to: date | None = Field(
        default=None, description="Last day of the requested period (inclusive; not before period_from and at most "
                                  "400 days after it); ecommerce_demo counts only orders dated on or before it. "
                                  "Null = no upper bound")

    @field_validator("period_from", "period_to")
    @classmethod
    def _period_dates(cls, value: date | None) -> date | None:
        return check_period_date(value)

    @model_validator(mode="after")
    def _one_source(self) -> RunRequest:
        if self.upload_id and self.source_path:
            raise ValueError("podaj upload_id albo source_path, nie oba")
        return self

    @model_validator(mode="after")
    def _period_order(self) -> RunRequest:
        check_period_range(self.period_from, self.period_to)
        return self


class UploadResponse(BaseModel):
    upload_id: str
    filename: str
    rows: int
    columns: list[str]
    mapping: dict[str, str]
    unmapped_columns: list[str]
    generated: list[str]
    warnings: list[str]
    confidence: float
    ready: bool
    run_payload: dict[str, Any]


class RunResult(BaseModel):
    run_id: str
    pipeline: str
    run_status: RunStatus
    data_status: DataStatus
    records_processed: int = 0
    report_path: str | None = None
    report_json_path: str | None = None
    report_html_path: str | None = None
    narrative_source: Literal["LLM", "TEMPLATE"] | None = None
    client_name: str | None = None
    execution_time_sec: float = 0.0
    started_at: datetime
    finished_at: datetime
    source_detail: str | None = None
    error: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class PipelineInfo(BaseModel):
    name: str
    description: str
    domain: str
    required_secrets: list[str]
    secrets_present: bool
    expected_data_status: DataStatus


class HealthResponse(BaseModel):
    """Publiczny, zredagowany status: bez sciezek, bez konfiguracji, bez mapy sekretow."""
    status: Literal["ok"] = "ok"
    app: str
    version: str
    mode: Literal["selfhost", "cloud"] = "selfhost"
    maintenance: bool = False
    timestamp: datetime


class ReadyResponse(BaseModel):
    status: Literal["ready", "not_ready"]


# ---------------------------------------------------------------------------
# CS2
# ---------------------------------------------------------------------------
class CS2Match(BaseModel):
    match_id: str
    played_at: datetime
    map: str
    team: str
    opponent: str
    result: Literal["WIN", "LOSS", "TIE"]
    score_team: int
    score_opponent: int
    kills: int = Field(ge=0)
    deaths: int = Field(ge=0)
    assists: int = Field(ge=0)
    headshots: int = Field(ge=0)
    adr: float = Field(ge=0, description="Average Damage per Round")
    rating: float = Field(ge=0, description="HLTV-like rating 2.0")
    rounds_played: int = Field(ge=1)
    mvps: int = Field(default=0, ge=0)

    @property
    def kd(self) -> float:
        return round(self.kills / self.deaths, 3) if self.deaths else float(self.kills)

    @property
    def hs_pct(self) -> float:
        return round(100 * self.headshots / self.kills, 2) if self.kills else 0.0


class CS2Metrics(BaseModel):
    matches: int
    wins: int
    losses: int
    ties: int
    win_rate: float
    kills: int
    deaths: int
    assists: int
    kd_ratio: float
    avg_rating: float
    avg_adr: float
    hs_pct: float
    form_score: float = Field(description="0-100, ważona forma z ostatnich meczów")
    form_trend: Literal["UP", "FLAT", "DOWN"]
    best_map: str | None
    worst_map: str | None
    map_breakdown: list[dict[str, Any]]
    last5: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# E-Commerce
# ---------------------------------------------------------------------------
class EcommerceOrder(BaseModel):
    order_id: str
    date: date
    product: str
    category: str
    revenue: float   # ujemny przychod i koszt = korekta/zwrot (mapper przepuszcza je z ostrzezeniem)
    # None = brak kosztu i zysku w pliku (cost_origin/profit_origin "missing"): NULL w DuckDB, nie 0
    cost: float | None
    profit: float | None
    discount: float = Field(ge=0, le=1, description="udział rabatu 0-1")
    # "unknown" = status w pliku, ktorego mapper nie rozpoznal (albo pusta komorka): poza wynikiem, pokazany obok
    status: Literal["completed", "refunded", "cancelled", "pending", "unknown"]
    quantity: int = Field(default=1, ge=1)
    # Pochodzenie kwot per wiersz (mapper pliku klienta). Domyslne wartosci = zrodla bez mappera (fixture, Apify).
    cost_origin: Literal["source", "explicit_zero", "derived_from_profit", "missing"] = "source"
    profit_origin: Literal["source", "derived", "missing"] = "source"
    # "generated" = w pliku nie bylo kolumny statusu (mapper przyjal completed)
    status_origin: Literal["source", "generated"] = "source"
    # zakres eksportu potwierdzony kolumnami export_start/export_end (ten sam w kazdym wierszu); None = brak potwierdzenia
    export_start: date | None = None
    export_end: date | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _norm_status(cls, v: Any) -> Any:
        return str(v).strip().lower() if v is not None else v

    @field_validator("cost", "profit", mode="before")
    @classmethod
    def _nan_is_missing(cls, v: Any) -> Any:
        """Pusta komorka z mappera (NaN) to brak wartosci, nie liczba."""
        return None if isinstance(v, float) and v != v else v


class EcommerceMetrics(BaseModel):
    orders_total: int
    orders_completed: int
    orders_refunded: int
    orders_cancelled: int
    revenue_total: float
    cost_total: float | None       # None gdy w wyniku jest wiersz bez kosztu (koszt niepelny)
    profit_total: float | None     # None gdy w wyniku jest wiersz bez kosztu (zysk niezweryfikowany)
    margin_pct: float | None       # None gdy przychod calkowity <= 0 albo zysk nieokreslony
    avg_order_value: float | None  # None gdy przychod calkowity <= 0
    avg_discount_pct: float
    loss_orders: list[dict[str, Any]]
    loss_orders_count: int
    loss_orders_total: float
    top_categories: list[dict[str, Any]]
    top_products: list[dict[str, Any]]
    anomalies: list[dict[str, Any]]
    weekly: list[dict[str, Any]] = []          # per tydzień ISO: orders, revenue, profit, margin_pct, aov
    wow: dict[str, Any] | None = None          # ostatni tydzień vs poprzedni (delty); None gdy < 2 tygodni
    # --- wiarygodnosc wyniku (pola dodane; znaczenie pol powyzej bez zmian) ---
    # revenue_total = revenue_completed + revenue_pending; statusy nierozpoznane sa poza wynikiem.
    revenue_completed: float = 0.0
    # brak kolumny statusu w pliku: kwota jest w wyniku, ale realizacja niepotwierdzona (nie liczy sie do zrealizowanych)
    revenue_unreported: float = 0.0
    orders_unreported: int = 0
    revenue_pending: float = 0.0
    orders_pending: int = 0
    orders_unknown_status: int = 0
    revenue_unknown_status: float = 0.0
    # pochodzenie kosztu w wierszach wyniku (completed + pending)
    rows_cost_source: int = 0
    rows_cost_explicit_zero: int = 0
    rows_cost_derived_from_profit: int = 0
    rows_cost_missing: int = 0
    rows_profit_from_source: int = 0
    rows_status_generated: int = 0
    # filtr okresu runu (period_from/period_to) — to NIE jest potwierdzenie, co obejmuje eksport
    period_from: str | None = None
    period_to: str | None = None
    # pokrycie eksportu potwierdzone osobno (od–do); bez potwierdzenia porownanie tygodni nie ma podstawy
    export_coverage: Literal["confirmed", "unconfirmed"] = "unconfirmed"
    export_from: str | None = None
    export_to: str | None = None
    # podstawa wnioskow: "ok" albo kod powodu wstrzymania
    wow_basis: str = "no_comparison"
    discount_advice_basis: str = "no_loss_orders"
    # zamowienia stratne ze znanym kosztem do sprawdzenia: liczby i kwoty, bez wniosku o przyczynie (bez wysylki do LLM)
    loss_review: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# UKSC EVIDENCE (artefakty techniczne stacji (raport statusu))
# ---------------------------------------------------------------------------
UKSC_SCHEMA_VERSION = "1.0"


class CheckStatus(str, Enum):
    PASS = "PASS"  # noqa: S105  status kontroli, nie haslo
    FAIL = "FAIL"
    WARN = "WARN"
    MANUAL = "MANUAL"            # wymaga poswiadczenia dokumentem / oswiadczeniem
    NA_NO_ADMIN = "NA_NO_ADMIN"  # collector uruchomiony bez uprawnien administratora
    ERROR = "ERROR"              # blad zbierania (wyjatek w collectorze) - nie zgadujemy


class EvidenceSource(str, Enum):
    POWERSHELL = "powershell"
    RMM = "rmm"                          # v2: eksport z RMM
    MANUAL_ATTESTATION = "manual_attestation"
    DOCUMENT = "document"


class UkscCheck(BaseModel):
    """Jedna kontrola techniczna zmapowana na wymog UKSC (art. 8 / zal. 4).

    Pola owner/exception_reason/last_test_date/reviewer wypelnia MSP po stronie raportu,
    collector ich nie zna - dlatego sa opcjonalne.
    """
    model_config = ConfigDict(extra="forbid")

    control_id: str = Field(..., pattern=r"^[A-Z]{2,5}-\d{2}$", description="np. ENC-01")
    uksc_ref: str = Field(..., description="np. 'art. 8 ust. 1 pkt 2 lit. k'")
    title: str
    status: CheckStatus
    evidence: dict[str, Any] = Field(default_factory=dict)
    evidence_source: EvidenceSource = EvidenceSource.POWERSHELL
    evidence_collected_at: datetime
    evidence_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    reference_threshold: str | None = Field(
        default=None, description="Prog referencyjny (np. 'OWU PZU Cyber: krytyczne poprawki <= 30 dni')"
    )
    owner: str | None = None
    exception_reason: str | None = None
    last_test_date: date | None = None
    reviewer: str | None = None
    reviewed_at: datetime | None = None


class UkscHost(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    os: str
    build: str
    domain_joined: bool = False
    is_admin_run: bool = False


class UkscSoftware(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    version: str | None = None
    publisher: str | None = None


class UkscPackage(BaseModel):
    """Kontrakt wyjscia collectora (tools/uksc-collector.ps1). Jeden plik JSON per stacja."""
    model_config = ConfigDict(extra="forbid")

    schema_version: str
    collector_version: str
    collected_at_utc: datetime
    host: UkscHost
    checks: list[UkscCheck]
    inventory: dict[str, Any] = Field(default_factory=dict)
    package_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @field_validator("schema_version")
    @classmethod
    def _schema_supported(cls, v: str) -> str:
        if v != UKSC_SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version {v!r}, expected {UKSC_SCHEMA_VERSION!r}")
        return v


class UkscMetrics(BaseModel):
    host: str
    collected_at_utc: datetime
    is_admin_run: bool
    checks_total: int
    passed: int
    failed: int
    warned: int
    manual: int
    na_no_admin: int
    errors: int
    coverage_pct: float = Field(description="udzial kontroli udokumentowanych automatycznie (PASS+FAIL+WARN)")
    pass_pct: float = Field(description="PASS / (PASS+FAIL+WARN), 0 gdy brak")
    by_article: list[dict[str, Any]]
    failed_controls: list[dict[str, Any]]
    manual_controls: list[dict[str, Any]]
    diff_vs_previous: dict[str, Any] | None = None
    # metryka paczki drukowana w raporcie, zeby odbiorca mogl sam zweryfikowac hash (review PR #9)
    package_sha256: str | None = None
    integrity: str | None = None
