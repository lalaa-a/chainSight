"""Validate built events against the server's own ingest models (sdk-design §10, contract tests)."""

from typing import Any

import pytest

from chainsight.core.fingerprint import Salt, resolve

schemas = pytest.importorskip("chainsight_server.ingest.schemas", reason="the server needs Python 3.12")

SALT = Salt(b"c" * 32, 1)


def validate(event: dict[str, Any]) -> dict[str, Any]:
    """The resolved event, after the server model for its type accepted it (raises otherwise)."""
    wire = resolve(event, SALT)
    schemas.MODELS[wire["type"]].model_validate(wire)
    return wire
