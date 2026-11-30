"""Katalog potokow: jedno miejsce na nazwy i cechy potokow (opis, sekrety, rodzaje uploadu, okres danych).

Z katalogu powstaja rejestr runnera (`app.pipelines.runner.PIPELINES`), typy nazw (`PipelineId` w API v1,
`PipelineName` w selfhost) i mapy uploadu API v1. Modul nie importuje niczego z `app`, wiec moga z niego
korzystac wszystkie warstwy bez cykli importow. `tests/test_pipeline_catalog.py` pilnuje zgodnosci.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

CS2_DEMO = "cs2_demo"
ECOMMERCE_DEMO = "ecommerce_demo"
UKSC_EVIDENCE = "uksc_evidence"


@dataclass(frozen=True)
class PipelineSpec:
    #: nazwa zapisywana w bazie, w nazwach plikow raportow i w odpowiedziach API
    id: str
    description: str
    domain: str
    #: rodzaje uploadu czytane przez potok; `None` = potok nie czyta pliku klienta
    upload_kinds: tuple[str, ...] | None
    #: czy runner filtruje rekordy po `period_from`/`period_to` (data zamowienia)
    supports_period: bool
    #: sekrety potrzebne do danych na zywo ze zrodla API (bez nich: fixture albo plik klienta)
    required_secrets: tuple[str, ...] = ()


CATALOG: tuple[PipelineSpec, ...] = (
    PipelineSpec(
        id=CS2_DEMO,
        description="CS2 portfolio pipeline: win rate, K/D, rating, ADR, form score",
        domain="esports",
        upload_kinds=None,
        supports_period=False,
        required_secrets=("FACEIT_API_KEY",),
    ),
    PipelineSpec(
        id=ECOMMERCE_DEMO,
        description="E-Commerce B2B demo: zamówienia, przychód, zysk, marża, anomalie, top kategorie",
        domain="ecommerce",
        upload_kinds=("csv", "xlsx"),
        supports_period=True,
        required_secrets=("APIFY_TOKEN",),
    ),
    PipelineSpec(
        id=UKSC_EVIDENCE,
        description="Kolektor artefaktów UKSC: kontrole techniczne stacji Windows zmapowane na art. 8 UKSC "
                    "(paczka z uksc-collector.ps1)",
        domain="compliance",
        upload_kinds=("package",),
        supports_period=False,
    ),
)

#: nazwy zapisywane, w kolejnosci katalogu (z niej powstaje enum `pipeline` w docs/openapi.json)
PIPELINE_IDS: tuple[str, ...] = tuple(spec.id for spec in CATALOG)

#: dodatkowe nazwy przyjmowane na wejsciu -> nazwa zapisywana
ALIASES: dict[str, str] = {}

# `Literal` wymaga literalow, nie zmiennych: listy ponizej musza odpowiadac katalogowi (pilnuje tego test).
#: nazwa potoku w API v1 i MCP (zawsze nazwa zapisywana)
PipelineId = Literal["cs2_demo", "ecommerce_demo", "uksc_evidence"]
#: nazwa potoku na wejsciu tras selfhost
PipelineName = Literal["cs2_demo", "ecommerce_demo", "uksc_evidence"]

_BY_ID: dict[str, PipelineSpec] = {spec.id: spec for spec in CATALOG}


def spec_of(name: str) -> PipelineSpec:
    """Opis potoku po nazwie zapisywanej; nieznana nazwa = `KeyError`."""
    return _BY_ID[name]


def upload_kinds_by_pipeline() -> dict[str, tuple[str, ...] | None]:
    """Potok -> rodzaje uploadu, ktore czyta (`None` = bez pliku klienta)."""
    return {spec.id: spec.upload_kinds for spec in CATALOG}


def suggested_pipeline_by_kind() -> dict[str, str]:
    """Rodzaj uploadu -> potok proponowany do uruchomienia (pierwszy w katalogu, ktory go czyta)."""
    out: dict[str, str] = {}
    for spec in CATALOG:
        for kind in spec.upload_kinds or ():
            out.setdefault(kind, spec.id)
    return out
