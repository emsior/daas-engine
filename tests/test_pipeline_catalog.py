"""Katalog potokow (`app.core.pipeline_catalog`): jedno zrodlo nazw, aliasow i cech potokow.

Typy `Literal`, rejestr runnera i mapy API v1 powstaja z katalogu; te testy pilnuja, zeby nic sie nie rozjechalo.
"""
from __future__ import annotations

from typing import get_args

from app.core import pipeline_catalog as catalog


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
