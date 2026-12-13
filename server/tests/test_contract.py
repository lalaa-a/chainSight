"""ADR-0011 drift check: the committed OpenAPI document equals what the app generates."""

from typing import get_args

from chainsight_server.contract import DOCUMENT, openapi_document
from chainsight_server.query.models import RunStatus, StatusCounts


def test_committed_openapi_document_is_current() -> None:
    assert DOCUMENT.read_text(encoding="utf-8") == openapi_document(), (
        "docs/api/openapi.json is out of date: run `uv run python -m chainsight_server.contract` and commit it"
    )


def test_status_counts_has_a_field_per_run_status() -> None:
    assert list(StatusCounts.model_fields) == list(get_args(RunStatus))
