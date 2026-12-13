"""The committed API contract (ADR-0011): docs/api/openapi.json, generated from the FastAPI app.

    uv run python -m chainsight_server.contract          # rewrite the committed document
    uv run python -m chainsight_server.contract --check  # exit 1 if it is out of date

tests/test_contract.py runs the check; web/ generates its TypeScript types from the same file.
A development tool: it needs a source checkout (the document lives in docs/, which no image ships).
"""

import json
import sys
from pathlib import Path

from .main import create_app
from .settings import Settings

DOCUMENT = Path(__file__).resolve().parents[2] / "docs" / "api" / "openapi.json"

# The schema does not depend on configuration. model_construct skips validation and the environment, so a
# developer's CHAINSIGHT_* variables cannot change or break the document.
_PLACEHOLDERS = Settings.model_construct(
    database_url="postgresql+asyncpg://unused/unused",
    public_ingest_url="http://ingest.invalid",
    allowed_origins=["http://dashboard.invalid"],
)


def openapi_document() -> str:
    """The OpenAPI document as committed: two-space JSON with a final newline."""
    return json.dumps(create_app(_PLACEHOLDERS).openapi(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    if argv not in ([], ["--check"]):
        print("usage: python -m chainsight_server.contract [--check]", file=sys.stderr)
        return 2
    current = openapi_document()
    if argv:
        if DOCUMENT.read_text(encoding="utf-8") != current:
            print(f"{DOCUMENT} is out of date: run `uv run python -m chainsight_server.contract`", file=sys.stderr)
            return 1
        return 0
    DOCUMENT.write_text(current, encoding="utf-8")
    print(f"wrote {DOCUMENT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
