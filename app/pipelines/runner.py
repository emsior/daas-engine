"""Orkiestrator pipeline'ów: source -> storage -> transform -> report -> run metadata.

Kontrakt: run() NIGDY nie rzuca wyjątku na zewnątrz. Błąd = RunResult(FAILED).
"""
from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.models import DataStatus, PipelineInfo, RunRequest, RunResult, RunStatus
from app.core.observability import exception_summary, redacted_request_urls
from app.reporting.generator import ReportGenerator
from app.sources.cs2_source import CS2Source, SourceResult
from app.sources.ecommerce_source import EcommerceSource
from app.sources.uksc_source import UkscSource
from app.storage.duckdb_client import DuckDBClient
from app.transforms.cs2_transform import transform_cs2
from app.transforms.ecommerce_transform import transform_ecommerce
from app.transforms.uksc_transform import transform_uksc

log = logging.getLogger(__name__)

#: `(procent 0-100, krotki komunikat)`; wolane z watku, w ktorym dziala run.
ProgressCallback = Callable[[int, str], None]


PIPELINES: dict[str, dict[str, Any]] = {
    "cs2_demo": {
        "description": "CS2 portfolio pipeline: win rate, K/D, rating, ADR, form score",
        "domain": "esports",
        "required_secrets": ["FACEIT_API_KEY"],
    },
    "ecommerce_demo": {
        "description": "E-Commerce B2B demo: zamówienia, przychód, zysk, marża, anomalie, top kategorie",
        "domain": "ecommerce",
        "required_secrets": ["APIFY_TOKEN"],
    },
    "uksc_evidence": {
        "description": "Kolektor artefaktów UKSC: kontrole techniczne stacji Windows zmapowane na art. 8 UKSC (paczka z uksc-collector.ps1)",
        "domain": "compliance",
        "required_secrets": [],
    },
}


class PipelineRunner:
    def __init__(self, settings: Settings | None = None, db: DuckDBClient | None = None):
        self.settings = settings or get_settings()
        self.db = db or DuckDBClient(self.settings.duckdb_file)
        self.reports = ReportGenerator(self.settings.reports_path, llm_api_key=self.settings.llm_api_key)

    # ------------------------------------------------------------------
    def list_pipelines(self) -> list[PipelineInfo]:
        status = self.settings.secrets_status()
        out = []
        for name, meta in PIPELINES.items():
            present = all(status.get(s, False) for s in meta["required_secrets"])
            out.append(PipelineInfo(
                name=name,
                description=meta["description"],
                domain=meta["domain"],
                required_secrets=meta["required_secrets"],
                secrets_present=present,
                expected_data_status=DataStatus.LIVE_DATA if present else DataStatus.MOCK_DATA,
            ))
        return out

    # ------------------------------------------------------------------
    def run(self, request: RunRequest, on_progress: ProgressCallback | None = None) -> RunResult:
        """Uruchamia pipeline. `on_progress(procent, komunikat)` jest wolane z watku runu na granicach etapow
        (zrodlo+transformacja -> raport); wyjatek z callbacku nie przerywa runu."""
        def progress(percent: int, message: str) -> None:
            if on_progress is None:
                return
            try:
                on_progress(percent, message)
            except Exception:  # noqa: BLE001
                log.warning("progress callback failed", exc_info=True)

        run_id = str(uuid.uuid4())
        started = datetime.utcnow()
        t0 = time.perf_counter()
        pipeline = request.pipeline
        log.info("run start pipeline=%s run_id=%s", pipeline, run_id)

        try:
            progress(10, "reading source")
            if self.settings.daas_policy_enforce:
                from app.core.policy import Budget, ReadFile, enforce
                audit_log_path = self.settings.audit_log_path
                if request.source_path:
                    enforce(
                        tool="read_file",
                        raw_args={"path": request.source_path},
                        schema=ReadFile,
                        fn=lambda path: path,
                        budget=Budget(),
                        role="analyst",
                        audit_log=audit_log_path,
                        workspace=self.settings.reports_path.parent,
                    )

            if pipeline == "cs2_demo":
                src, metrics, records = self._run_cs2(run_id, request.force_mock)
            elif pipeline == "ecommerce_demo":
                src, metrics, records = self._run_ecommerce(run_id, request.force_mock, request.source_path,
                                                            period=(request.period_from, request.period_to))
            elif pipeline == "uksc_evidence":
                src, metrics, records = self._run_uksc(run_id, request.force_mock, request.source_path,
                                                       request.client_name)
            else:
                raise ValueError(f"unknown pipeline: {pipeline}")
            if src.data_status == DataStatus.BLOCKED_MISSING_SECRET and not src.records:
                raise FileNotFoundError(src.detail)
            progress(60, "metrics computed")

            rep = self.reports.write(
                pipeline, run_id, src.data_status, metrics, src.detail, records, started,
                client_name=request.client_name, language=request.language,
            )
            progress(90, "report written")
            finished = datetime.utcnow()
            result = RunResult(
                run_id=run_id,
                pipeline=pipeline,
                run_status=RunStatus.SUCCESS if records else RunStatus.PARTIAL,
                data_status=src.data_status,
                records_processed=records,
                report_path=str(rep.md),
                report_json_path=str(rep.json),
                report_html_path=str(rep.html),
                narrative_source=rep.narrative_source,
                client_name=request.client_name,
                execution_time_sec=round(time.perf_counter() - t0, 3),
                started_at=started,
                finished_at=finished,
                source_detail=src.detail,
                metrics=_summary(metrics),
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("run failed pipeline=%s run_id=%s", pipeline, run_id)
            result = RunResult(
                run_id=run_id,
                pipeline=pipeline,
                run_status=RunStatus.FAILED,
                data_status=DataStatus.BLOCKED_MISSING_SECRET,
                records_processed=0,
                client_name=request.client_name,
                execution_time_sec=round(time.perf_counter() - t0, 3),
                started_at=started,
                finished_at=datetime.utcnow(),
                error=f"{type(exc).__name__}: {exc}",
            )

        self.db.upsert_run(result.model_dump())
        if request.notify:
            self._notify(result)
        log.info("run done pipeline=%s status=%s data=%s records=%s", pipeline, result.run_status.value,
                 result.data_status.value, result.records_processed)
        return result

    # ------------------------------------------------------------------
    def _run_cs2(self, run_id: str, force_mock: bool) -> tuple[SourceResult, Any, int]:
        src = CS2Source(self.settings).fetch(force_mock=force_mock)
        n = self.db.write_cs2_matches(run_id, src.records, src.data_status.value)
        return src, transform_cs2(src.records), n

    def _run_ecommerce(self, run_id: str, force_mock: bool, source_path: str | None = None,
                       period: tuple[date | None, date | None] = (None, None)) -> tuple[SourceResult, Any, int]:
        src = EcommerceSource(self.settings).fetch(force_mock=force_mock, source_path=source_path)
        if period != (None, None):
            # zakres zamowiony przez klienta: filtr PRZED zapisem i metrykami (raport, DuckDB i zakres runu
            # widza te same rekordy); zero rekordow po filtrze = istniejaca sciezka `no_records`
            src = _filter_period(src, *period)
        n = self.db.write_ecommerce_orders(run_id, src.records, src.data_status.value)
        # filtr okresu runu NIE potwierdza zakresu eksportu: potwierdzaja go tylko kolumny export_start/export_end
        # pliku (transform_ecommerce, wow_basis "export_coverage_unconfirmed" bez nich)
        return src, transform_ecommerce(src.records, period=period), n

    def _run_uksc(self, run_id: str, force_mock: bool, source_path: str | None,
                  client_name: str | None) -> tuple[SourceResult, Any, int]:
        src = UkscSource(self.settings).fetch(force_mock=force_mock, source_path=source_path)
        if not src.records:
            return src, None, 0
        host = src.raw_meta["host"]
        # run musi istniec w tabeli runs zanim policzymy "poprzedni" - wpis wstepny, nadpisany na koncu run()
        self.db.upsert_run({"run_id": run_id, "pipeline": "uksc_evidence", "run_status": RunStatus.PARTIAL,
                            "data_status": src.data_status, "started_at": datetime.utcnow(),
                            "client_name": client_name})
        n = self.db.write_uksc_package(run_id, host, src.records, src.raw_meta, src.data_status.value, client_name)
        prev_id = self.db.previous_uksc_run(host["name"], run_id)
        prev_df = self.db.read_uksc_checks(prev_id) if prev_id else None
        metrics = transform_uksc(src.records, host, src.raw_meta["collected_at_utc"], prev_df)
        metrics.package_sha256 = src.raw_meta.get("package_sha256")
        metrics.integrity = src.raw_meta.get("integrity")
        return src, metrics, n

    # ------------------------------------------------------------------
    def _notify(self, result: RunResult) -> None:
        if not self.settings.has_discord:
            log.info("DISCORD_WEBHOOK_URL missing -> notification skipped")
            return
        content = (
            f"**DaaS run** `{result.pipeline}` → {result.run_status.value} / {result.data_status.value}\n"
            f"records: {result.records_processed} · {result.execution_time_sec}s · run_id `{result.run_id[:8]}`"
        )
        try:
            with redacted_request_urls():  # sekret webhooka jest w sciezce adresu
                httpx.post(self.settings.discord_webhook_url, json={"content": content}, timeout=5.0)
        except Exception as exc:  # noqa: BLE001
            log.warning("discord notify failed: %s", exception_summary(exc))


def _day(value: Any) -> date | None:
    """Data rekordu jako `date` (`datetime` -> sam dzien); inny typ -> None (rekord poza kazdym zakresem)."""
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def _filter_period(src: SourceResult, start: date | None, end: date | None) -> SourceResult:
    """Rekordy z data (pole `date`) w zakresie `start..end` wlacznie; None = brak granicy z tej strony.

    `detail` dostaje dopisek z zakresem i licznikami (bez danych klienta), np.
    `period 2026-08-01..2026-08-07 (8 of 15 records)`; rekordy bez czytelnej daty nie moga trafic do zakresu
    i sa liczone osobno: `(... records, 2 without a date)`."""
    total = len(src.records)
    undated = 0
    kept: list[dict[str, Any]] = []
    for record in src.records:
        day = _day(record.get("date"))
        if day is None:
            undated += 1
        elif (start is None or day >= start) and (end is None or day <= end):
            kept.append(record)
    label = f"{start.isoformat() if start else ''}..{end.isoformat() if end else ''}"
    note = f"period {label} ({len(kept)} of {total} records"
    note += f", {undated} without a date)" if undated else ")"
    src.records = kept
    src.detail = f"{src.detail} | {note}" if src.detail else note
    return src


def _summary(metrics: Any) -> dict[str, Any]:
    """Kompaktowe metryki do odpowiedzi API (pełne w raporcie JSON)."""
    d = metrics.model_dump() if hasattr(metrics, "model_dump") else dict(metrics)
    keep = [k for k, v in d.items() if not isinstance(v, (list, dict))]
    out = {k: d[k] for k in keep}
    if "wow" in d:                       # e-commerce: delta tydzień-do-tygodnia jest mała i kluczowa dla alertów w n8n
        out["wow"] = d["wow"]
        out["weeks_in_data"] = len(d.get("weekly") or [])
    return out
