"""The permissions report (query-api §9; backend-design §11, permissions report aggregation)."""

import json
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, time, timedelta
from typing import Literal, get_args

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ..findings import RULESET_VERSION, ProjectRules
from ..findings.usage import report_sets
from .models import AgentFinding, AgentPermissions, CredentialKind, PermissionsReport, PermissionsWindow
from .runs import iso

Window = Literal["7d", "30d"]
DAYS: dict[str, int] = {"7d": 7, "30d": 30}
LOW_CONFIDENCE_RUNS = 5
FINDINGS_PER_AGENT = 20
_KINDS = set(get_args(CredentialKind))

_SCOPES = text("""
SELECT agent, scope, sum(held_runs) AS held, sum(used_runs) AS used, sum(requested_runs) AS requested
FROM permission_usage_daily
WHERE project_id = :p AND day >= :since
GROUP BY agent, scope
""")

_AGENTS = text("""
SELECT agent, runs_observed, credential_kind_calls FROM agent_usage_daily
WHERE project_id = :p AND day >= :since
""")

_CATALOG = text("SELECT name, last_seen, declared_needs FROM agents WHERE project_id = :p AND name = ANY(:names)")

_RULES = text("SELECT identity_scopes, sensitive_scope_patterns FROM projects WHERE project_id = :p")

# Run-level findings that name the agent, from runs that started in the window, newest first.
_FINDINGS = text("""
SELECT agent, finding_id, trace_id, code, severity, title FROM (
    SELECT a.agent, f.finding_id, f.trace_id, f.code, f.severity, f.title,
           row_number() OVER (PARTITION BY a.agent
                              ORDER BY r.started_at DESC, f.trace_id DESC, f.finding_id) AS n
    FROM findings f
    JOIN runs r ON r.project_id = f.project_id AND r.trace_id = f.trace_id
    CROSS JOIN LATERAL unnest(f.agents) AS a(agent)
    WHERE f.project_id = :p AND f.scope = 'run' AND r.started_at >= :from
      AND f.code IN ('excess_privilege', 'credential_forwarded', 'credential_shared')
      AND a.agent = ANY(:names)
) ranked
WHERE n <= :limit
ORDER BY agent, n
""")


async def permissions_report(conn: AsyncConnection, project_id: uuid.UUID, window: Window,
                             now: datetime) -> PermissionsReport:  # fmt: skip
    days = DAYS[window]
    # Whole UTC days: today and the days before it. Usage and findings share this start.
    since = now.astimezone(UTC).date() - timedelta(days=days - 1)
    start = datetime.combine(since, time(), tzinfo=UTC)
    p = {"p": project_id, "since": since}

    sums: dict[str, dict[str, tuple[int, int, int]]] = defaultdict(dict)
    for r in await conn.execute(_SCOPES, p):
        sums[r.agent][r.scope] = (r.held, r.used, r.requested)
    runs: Counter[str] = Counter()
    kinds: dict[str, Counter[str]] = defaultdict(Counter)
    for r in await conn.execute(_AGENTS, p):
        runs[r.agent] += r.runs_observed
        calls = r.credential_kind_calls if isinstance(r.credential_kind_calls, dict) \
            else json.loads(r.credential_kind_calls)  # fmt: skip
        kinds[r.agent].update({k: n for k, n in calls.items() if k in _KINDS})

    names = sorted(set(sums) | set(runs))
    identity, patterns = (await conn.execute(_RULES, {"p": project_id})).one()
    rules = ProjectRules(tuple(identity), tuple(patterns))
    catalog = {r.name: r for r in await conn.execute(_CATALOG, {"p": project_id, "names": names})}
    findings: dict[str, list[AgentFinding]] = defaultdict(list)
    for r in await conn.execute(_FINDINGS, {"p": project_id, "from": start, "names": names,
                                            "limit": FINDINGS_PER_AGENT}):  # fmt: skip
        findings[r.agent].append(AgentFinding(finding_id=r.finding_id, trace_id=r.trace_id, code=r.code,
                                              severity=r.severity, title=r.title))  # fmt: skip

    agents = []
    columns: set[str] = set()
    for name in names:
        scopes = sums.get(name, {})
        known = catalog.get(name)
        sets = report_sets(
            (s for s, n in scopes.items() if n[0] > 0), (s for s, n in scopes.items() if n[1] > 0),
            (s for s, n in scopes.items() if n[2] > 0), rules, known.declared_needs if known else (),
        )  # fmt: skip
        columns.update(scopes, sets.suggested)
        agents.append(AgentPermissions(
            agent=name, granted=sets.granted, used=sets.used, requested_only=sets.requested_only,
            unused=sets.unused, suggested=sets.suggested, sensitive_unused=sets.sensitive_unused,
            credential_kinds=dict(sorted(kinds[name].items())), runs_observed=runs[name],
            confidence="low" if runs[name] < LOW_CONFIDENCE_RUNS else "ok",
            last_seen=iso(known.last_seen) if known else "", findings=findings[name],
        ))  # fmt: skip
    return PermissionsReport(
        window=PermissionsWindow(label=window, from_=iso(start) or "", to=iso(now) or ""),
        scopes=sorted(columns),
        agents=agents,
        generated_at=iso(now) or "",
        ruleset_version=RULESET_VERSION,
    )
