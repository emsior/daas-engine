"""Katalog potokow (`app.core.pipeline_catalog`): jedno zrodlo nazw, aliasow i cech potokow.

Typy `Literal`, rejestr runnera i mapy API v1 powstaja z katalogu; te testy pilnuja, zeby nic sie nie rozjechalo.

Alias `sales_weekly` (faza A): nazwa kanoniczna potoku sprzedazy, przyjmowana na wejsciu tras selfhost.
Zapis, pliki raportow i odpowiedzi zostaja przy `ecommerce_demo`; API v1 i MCP przyjmuja tylko nazwy zapisywane
(alias w v1 zmienilby enum `pipeline` w docs/openapi.json: to faza B).
"""
from __future__ import annotations

from typing import get_args

from fastapi.testclient import TestClient

from app.core import pipeline_catalog as catalog
from app.core.config import Settings
from tests.conftest import PROJECT_ROOT
from tests.test_jobs import jobs_url
from tests.v1_helpers import key_headers, seed_org

CSV_BYTES = (PROJECT_ROOT / "data" / "fixtures" / "client_export_pl.csv").read_bytes()


def test_literal_types_list_the_catalog():
    from app.api.v1.schemas import PipelineId
    from app.core.models import PipelineName

    # kolejnosc ma znaczenie: z niej powstaje enum `pipeline` w docs/openapi.json
    assert get_args(PipelineId) == catalog.PIPELINE_IDS
    assert set(get_args(PipelineName)) == set(catalog.PIPELINE_IDS) | set(catalog.ALIASES)


def test_registry_maps_come_from_the_catalog():
    from app.api.v1.jobs import PIPELINE_UPLOAD_KINDS
    from app.api.v1.uploads import SUGGESTED_PIPELINE
    from app.pipelines.runner import PIPELINES

    assert tuple(PIPELINES) == catalog.PIPELINE_IDS
    assert PIPELINE_UPLOAD_KINDS == {spec.id: spec.upload_kinds for spec in catalog.CATALOG}
    assert SUGGESTED_PIPELINE == {"csv": "ecommerce_demo", "xlsx": "ecommerce_demo", "package": "uksc_evidence"}


def test_period_support_matches_the_pipelines_that_read_an_export():
    assert [spec.id for spec in catalog.CATALOG if spec.supports_period] == ["ecommerce_demo"]
    for spec in catalog.CATALOG:
        if spec.supports_period:
            assert "csv" in (spec.upload_kinds or ())


def test_sales_weekly_is_an_alias_of_the_stored_name():
    assert catalog.ALIASES == {"sales_weekly": "ecommerce_demo"}
    assert catalog.stored_name("sales_weekly") == "ecommerce_demo"
    for name in catalog.PIPELINE_IDS:
        assert catalog.stored_name(name) == name
    assert catalog.canonical_name("ecommerce_demo") == "sales_weekly"
    assert catalog.canonical_name("sales_weekly") == "sales_weekly"
    assert catalog.canonical_name("cs2_demo") == "cs2_demo"
    assert catalog.canonical_name("uksc_evidence") == "uksc_evidence"


def test_run_request_keeps_the_stored_name():
    from app.core.models import RunRequest

    assert RunRequest(pipeline="sales_weekly").pipeline == "ecommerce_demo"
    assert RunRequest(pipeline="ecommerce_demo").pipeline == "ecommerce_demo"


def test_selfhost_upload_run_by_alias_needs_no_apify_token(client: TestClient):
    # conftest czysci sekrety zrodel, w tym APIFY_TOKEN: bieg z pliku klienta go nie potrzebuje
    up = client.post("/upload", files={"file": ("export.csv", CSV_BYTES, "text/csv")})
    assert up.status_code == 200, up.text
    r = client.post("/run", json={"pipeline": "sales_weekly", "upload_id": up.json()["upload_id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pipeline"] == "ecommerce_demo"
    assert body["run_status"] == "SUCCESS" and body["data_status"] == "LIVE_DATA"
    assert body["records_processed"] == 15


def test_selfhost_latest_report_answers_under_the_alias(client: TestClient):
    assert client.post("/run", json={"pipeline": "ecommerce_demo"}).status_code == 200
    by_alias = client.get("/reports/sales_weekly/latest", params={"fmt": "md"})
    by_name = client.get("/reports/ecommerce_demo/latest", params={"fmt": "md"})
    assert by_alias.status_code == 200, by_alias.text
    assert by_alias.content == by_name.content
    assert client.get("/reports/not_a_pipeline/latest").status_code == 404


def test_api_v1_jobs_accept_only_stored_names(cloud_client: TestClient, cloud_settings: Settings):
    org = seed_org(cloud_settings)
    r = cloud_client.post(jobs_url(org.org_id), json={"pipeline": "sales_weekly", "force_mock": True},
                          headers=key_headers(org.api_key))
    assert r.status_code == 422, r.text


def test_pipelines_listing_shows_the_canonical_name_and_the_optional_token(client: TestClient):
    by_name = {p["name"]: p for p in client.get("/pipelines").json()}
    assert set(by_name) == set(catalog.PIPELINE_IDS)  # alias nie jest osobnym potokiem
    sales = by_name["ecommerce_demo"]
    assert sales["canonical_name"] == "sales_weekly"
    assert sales["description"].startswith("Weekly sales report")
    # bieg z pliku klienta nie potrzebuje tokenu; token wlacza tylko opcjonalne zrodlo API
    assert sales["required_secrets"] == [] and sales["optional_secrets"] == ["APIFY_TOKEN"]
    assert sales["expected_data_status"] == "MOCK_DATA"  # bez tokenu i bez pliku: dane przykladowe
    assert by_name["cs2_demo"]["canonical_name"] == "cs2_demo"
    assert by_name["uksc_evidence"]["optional_secrets"] == []


def test_optional_token_makes_the_expected_data_live(settings: Settings):
    from app.pipelines.runner import PipelineRunner

    runner = PipelineRunner(settings.model_copy(update={"apify_token": "TEST-apify-token"}))
    by_name = {p.name: p for p in runner.list_pipelines()}
    assert by_name["ecommerce_demo"].expected_data_status.value == "LIVE_DATA"
    assert by_name["ecommerce_demo"].secrets_present is True


def test_selfhost_latest_run_filter_accepts_the_alias(client: TestClient):
    run_id = client.post("/run", json={"pipeline": "sales_weekly"}).json()["run_id"]
    by_alias = client.get("/runs/latest", params={"pipeline": "sales_weekly"})
    assert by_alias.status_code == 200, by_alias.text
    assert by_alias.json()["run_id"] == run_id
    assert by_alias.json()["pipeline"] == "ecommerce_demo"
    assert client.get("/runs/latest", params={"pipeline": "ecommerce_demo"}).json()["run_id"] == run_id


def test_secrets_present_covers_only_required_secrets(client: TestClient):
    # bez APIFY_TOKEN: zaden sekret nie jest wymagany (secrets_present), a bez pliku dane sa przykladowe
    sales = {p["name"]: p for p in client.get("/pipelines").json()}["ecommerce_demo"]
    assert sales["secrets_present"] is True
    assert sales["expected_data_status"] == "MOCK_DATA"
