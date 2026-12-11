"""Sekrety integracji trybu selfhost poza logami: token Apify (parametr zapytania) i adres webhooka Discorda
(sekret w sciezce). Przy tych wywolaniach linia `HTTP Request:` klienta httpx ma tylko schemat i host adresu,
a ostrzezenie o bledzie niesie typ wyjatku (i status HTTP), nie komunikat z pelnym adresem.

Siec nie jest uzywana: podstawiony jest `httpx.HTTPTransport.handle_request` (domyslny transport kazdego klienta,
takze `httpx.post`), wiec linia klienta httpx powstaje tak jak przy prawdziwym wywolaniu.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import httpx
import pandas as pd
import pytest

from app.core.config import Settings
from app.core.models import DataStatus, RunRequest, RunStatus
from app.pipelines.runner import PipelineRunner
from app.sources.ecommerce_source import EcommerceSource
from app.storage.duckdb_client import DuckDBClient

#: Syntetyczna tajna czesc (konwencja jak w test_notify_webhook.py): nie moze trafic do logow.
HIDDEN = "placeholderplaceholder"
APIFY_TOKEN = f"apify-{HIDDEN}"
DISCORD_URL = f"https://discord.com/api/webhooks/0000/{HIDDEN}"


@dataclass
class Network:
    """Podstawiony transport: odpowiada statusem i cialem albo rzuca `error`; zapamietuje wyslane zadania."""

    status: int = 200
    content: bytes = b"[]"
    error: Exception | None = None
    requests: list[httpx.Request] = field(default_factory=list)

    def reply(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return httpx.Response(self.status, content=self.content, headers={"content-type": "application/json"})


@pytest.fixture()
def network(monkeypatch: pytest.MonkeyPatch) -> Network:
    net = Network()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _transport, request: net.reply(request))
    return net


def httpx_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "httpx"]


def apify_settings(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("APIFY_DATASET_ID", "dataset-0001")
    return settings.model_copy(update={"apify_token": APIFY_TOKEN})


def discord_runner(settings: Settings) -> PipelineRunner:
    configured = settings.model_copy(update={"discord_webhook_url": DISCORD_URL})
    return PipelineRunner(settings=configured, db=DuckDBClient(configured.duckdb_file))


# ================================================================ Apify (token w zapytaniu)
def test_apify_error_keeps_the_token_out_of_the_request_line_and_the_warning(settings, monkeypatch, network, caplog):
    caplog.set_level(logging.INFO)
    network.status = 401
    result = EcommerceSource(apify_settings(settings, monkeypatch)).fetch()
    assert result.data_status == DataStatus.MOCK_DATA          # blad Apify -> nastepne zrodlo (fixture)
    (sent,) = network.requests
    assert sent.url.params["token"] == APIFY_TOKEN              # samo wywolanie nadal niesie token
    assert HIDDEN not in caplog.text
    (line,) = httpx_lines(caplog)
    assert "GET https://api.apify.com/... " in line and "401" in line
    assert any(r.getMessage() == "Apify fetch failed (HTTPStatusError 401) -> next source" for r in caplog.records)


def test_apify_success_returns_live_data_with_a_redacted_request_line(settings, monkeypatch, network, caplog):
    caplog.set_level(logging.INFO)
    rows = pd.read_csv(settings.fixtures_path / "ecommerce_orders.csv")
    network.content = rows.to_json(orient="records").encode()
    result = EcommerceSource(apify_settings(settings, monkeypatch)).fetch()
    assert result.data_status == DataStatus.LIVE_DATA and len(result.records) == len(rows)
    assert HIDDEN not in caplog.text
    (line,) = httpx_lines(caplog)
    assert "GET https://api.apify.com/... " in line and "200 OK" in line


# ================================================================ Discord (sekret w sciezce adresu)
def test_discord_notification_keeps_the_webhook_address_out_of_the_logs(settings, network, caplog):
    caplog.set_level(logging.INFO)
    network.status = 204
    result = discord_runner(settings).run(RunRequest(pipeline="ecommerce_demo", notify=True))
    assert result.run_status == RunStatus.SUCCESS
    (sent,) = network.requests
    assert str(sent.url) == DISCORD_URL                         # adres w samym wywolaniu bez zmian
    assert HIDDEN not in caplog.text
    (line,) = httpx_lines(caplog)
    assert "POST https://discord.com/... " in line


def test_a_failed_discord_notification_logs_only_the_error_type(settings, network, caplog):
    caplog.set_level(logging.INFO)
    network.error = httpx.ConnectError(f"connection to {DISCORD_URL} failed")
    discord_runner(settings).run(RunRequest(pipeline="ecommerce_demo", notify=True))
    assert HIDDEN not in caplog.text
    assert any(r.getMessage() == "discord notify failed: ConnectError" for r in caplog.records)


# ================================================================ zakres redakcji
def test_the_redaction_applies_only_inside_the_block(network, caplog):
    from app.core.observability import redacted_request_urls

    caplog.set_level(logging.INFO)
    with redacted_request_urls():
        httpx.get(f"https://hooks.example.test/daas/{HIDDEN}?sig={HIDDEN}")
    with pytest.raises(RuntimeError), redacted_request_urls():
        raise RuntimeError("the block ends with an exception")
    httpx.get("https://hooks.example.test/daas/status")
    inside, outside = httpx_lines(caplog)
    assert "GET https://hooks.example.test/... " in inside and HIDDEN not in inside
    assert "GET https://hooks.example.test/daas/status " in outside     # poza blokiem linia bez zmian
