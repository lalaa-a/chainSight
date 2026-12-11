"""S2-S7 through ingest, the projector and settlement: stored verdicts, findings and run status equal
the findings-rules §7 oracle (WS2-05 acceptance). S1 is test_settlement's S1 test.
"""

from datetime import timedelta

import pytest
from sqlalchemy import text

from .scenarios import SCENARIOS
from .test_findings import ORACLE
from .test_ingest_api import make_project
from .test_projector import send
from .test_settlement import _run, _runner


@pytest.mark.parametrize("name", sorted(SCENARIOS))
async def test_scenario_stream_settles_to_the_oracle(name: str, client, db, settings) -> None:
    project = await make_project(db)
    await send(client, project, SCENARIOS[name]())
    last = (await _run(db, project.id)).last_ingest_at
    await _runner(db, settings, last + timedelta(seconds=10)).run_once()

    _, verdicts, findings, status = ORACLE[name]
    async with db.connect() as conn:
        p = {"p": project.id}
        steps = await conn.execute(text("SELECT operation, verdict FROM steps WHERE project_id = :p"), p)
        found = await conn.execute(
            text("SELECT code, severity, subject_type, subject_id FROM findings WHERE project_id = :p"), p)  # fmt: skip
        run = await _run(db, project.id)
        assert {r.operation: r.verdict for r in steps} == verdicts
        assert {tuple(r) for r in found} == findings
    assert run.settled_at is not None
    assert run.status == status
