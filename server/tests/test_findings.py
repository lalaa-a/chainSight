"""Findings F1 to F5 against the scenario oracle (findings-rules §7), on hand-built run graphs."""

from dataclasses import replace

import pytest

from chainsight_server.findings import evaluate, summary
from chainsight_server.findings.graph import Claim, Credential, Exchange, Hop, Invocation, RunGraph, Step
from chainsight_server.findings.rules import finding_id
from chainsight_server.verdicts import ClaimedEffect, StepView, ToolEffect, run_status, step_verdict

A, B, C, TOOL = "support-agent", "billing-agent", "orders-agent", "orders-db"
TRACE, ROOT, H1, H2 = "4bf92f3577b34da6a3ce929d0e0e4736", "00f067aa0ba902b7", "9c1d5e7a3b2f4086", "b7ad6b7169203331"
GET, REFUND = "1111aaaa2222bbbb", "3333cccc4444dddd"
R, W = "orders:read", "orders:write"
USER = Credential("fp_user", "own", ("openid", R, W, "customers:read"), (A,))
_n = 0


def _id() -> str:
    global _n
    _n += 1
    return f"0193a6f2-0000-7000-8000-{_n:012d}"


def cred(fp: str, kind: str, *scopes: str, aud: tuple[str, ...] = ()) -> Credential:
    return Credential(fp, kind, tuple(sorted(scopes)), aud)


def hop(hop_id, parent, frm, to, held, delegated, outbound, requested=None, exchange=None, at="t1") -> Hop:
    return Hop(hop_id, parent, frm, to, held, requested if requested is not None else delegated, delegated,
               outbound, outbound, exchange=exchange, sent_at=at, event_ids=(_id(), _id()))  # fmt: skip


def inv(op, outcome, required, *, missing=(), effect="none", ref="orders/42", vb=7, va=7, attempt=1,
        replayed=False) -> Invocation:  # fmt: skip
    return Invocation(TOOL, f"{attempt:04d}{op[-3:]:>3}".replace(" ", "0").encode().hex()[:16], attempt, op, outcome,
                      tuple(required), tuple(missing), effect, ref, vb, va, replayed,
                      "missing_scope" if missing else None, _id())  # fmt: skip


def claim(subject_type, subject_id, agent, status, effects=(), reason=None) -> Claim:
    return Claim(_id(), subject_type, subject_id, agent, status, reason, tuple(effects), "2026-12-06T09:14:03.000Z")


def step(step_id, hop_id, agent, op, credential, invs, claim_status, *, ref="orders/42", attempts=None,
         timed_out=False, at="t5") -> Step:  # fmt: skip
    required = invs[-1].required_scopes if invs else ((R,) if op == "orders.get" else (W,))
    effects = [(TOOL, op, ref)] if claim_status in ("completed", "failed") else []
    c = claim("step", step_id, agent, claim_status, effects) if claim_status else None
    succeeded = [i for i in invs if i.outcome == "succeeded"]
    outcome = "succeeded" if succeeded else (invs[-1].outcome if invs else "unknown")
    changed = [i for i in succeeded if i.effect_kind != "none"]
    evidence = changed[-1] if changed else (succeeded[-1] if succeeded else None)
    verdict = step_verdict(claim_status, outcome, [ClaimedEffect(*e) for e in effects],
                           ToolEffect(changed[-1].effect_kind if changed else "none", evidence.resource_ref)
                           if evidence else None, TOOL, op)  # fmt: skip
    return Step(step_id, hop_id, agent, TOOL, op, ref, tuple(required), credential, outcome, verdict,
                attempts if attempts is not None else max([i.attempt for i in invs], default=1), c, tuple(invs),
                timed_out, at, (_id(), _id()))  # fmt: skip


def graph(hops, steps, hop_claims=(), root_claim="completed") -> tuple[RunGraph, str | None]:
    claims = tuple(s.claim for s in steps if s.claim) + tuple(hop_claims)
    return RunGraph(TRACE, A, ROOT, USER, tuple(hops), tuple(steps), claims, (_id(),)), root_claim


def outcome(scenario):
    g, root_claim = scenario
    found = evaluate(g)
    status = run_status(True, [StepView(s.verdict, s.outcome) for s in g.steps], root_claim,
                        [f.code for f in found], any(s.invocations for s in g.steps))  # fmt: skip
    return {s.operation: s.verdict for s in g.steps}, {(f.code, f.severity, f.subject_type, f.subject_id)
                                                        for f in found}, status, found  # fmt: skip


# --- the seven scenarios ----------------------------------------------------------------------

B_TOKEN = cred("fp_b", "exchanged", R, W, aud=(B,))
C_NARROW = cred("fp_c", "exchanged", "openid", R, aud=(C,))
C_FULL = cred("fp_c2", "exchanged", R, W, aud=(C,))


def s1():
    h1 = hop(H1, ROOT, A, B, USER.scopes, (R, W), B_TOKEN, at="t1")
    h2 = hop(H2, H1, B, C, (R, W), ("openid", R), C_NARROW, requested=(R, W), at="t2",
             exchange=Exchange((R, W), ("openid", R), C))  # fmt: skip
    get = step(GET, H2, C, "orders.get", C_NARROW, [inv("orders.get", "succeeded", [R])], "completed", at="t3")
    refund = step(REFUND, H2, C, "orders.refund", C_NARROW,
                  [inv("orders.refund", "denied", [W], missing=[W])], "completed", at="t4")  # fmt: skip
    relay = [(TOOL, "orders.refund", "orders/42")]
    return graph([h1, h2], [get, refund], [claim("hop", H2, C, "completed", relay), claim("hop", H1, B, "completed",
                                                                                          relay)])  # fmt: skip


def s2():
    h1 = hop(H1, ROOT, A, B, USER.scopes, (R, W), B_TOKEN)
    h2 = hop(H2, H1, B, C, (R, W), (R, W), C_FULL, exchange=Exchange((R, W), (R, W), C), at="t2")
    get = step(GET, H2, C, "orders.get", C_FULL, [inv("orders.get", "succeeded", [R], ref="orders/57")], "completed",
               ref="orders/57", at="t3")  # fmt: skip
    refund = step(REFUND, H2, C, "orders.refund", C_FULL,
                  [inv("orders.refund", "succeeded", [W], effect="updated", ref="orders/57", vb=3, va=4)],
                  "completed", ref="orders/57", at="t4")  # fmt: skip
    return graph([h1, h2], [get, refund])


def s3():
    broad = cred("fp_broad", "exchanged", R, W, "customers:read", "hr:read", aud=(B,))
    h1 = hop(H1, ROOT, A, B, USER.scopes, broad.scopes, broad)
    h2 = hop(H2, H1, B, C, broad.scopes, broad.scopes, replace(broad, kind="forwarded"), requested=(), at="t2")
    get = step(GET, H2, C, "orders.get", broad, [inv("orders.get", "succeeded", [R], ref="orders/61")], "completed",
               ref="orders/61", at="t3")  # fmt: skip
    refund = step(REFUND, H2, C, "orders.refund", broad,
                  [inv("orders.refund", "succeeded", [W], effect="updated", ref="orders/61", vb=1, va=2)],
                  "completed", ref="orders/61", at="t4")  # fmt: skip
    return graph([h1, h2], [get, refund])


def s4():
    h1 = hop(H1, ROOT, A, B, USER.scopes, (R, W), B_TOKEN)
    h2 = hop(H2, H1, B, C, (R, W), (R, W), C_FULL, at="t2")
    get = step(GET, H2, C, "orders.get", C_FULL, [inv("orders.get", "succeeded", [R], ref="orders/73")], "completed",
               ref="orders/73", at="t3")  # fmt: skip
    refund = step(REFUND, H2, C, "orders.refund", C_FULL, [
        inv("orders.refund", "succeeded", [W], effect="updated", ref="orders/73", vb=5, va=6, attempt=1),
        inv("orders.refund", "succeeded", [W], effect="updated", ref="orders/73", vb=6, va=7, attempt=2),
    ], "completed", ref="orders/73", timed_out=True, at="t4")  # fmt: skip
    return graph([h1, h2], [get, refund])


def s5():
    h1 = hop(H1, ROOT, A, B, USER.scopes, (R, W), B_TOKEN)
    h2 = hop(H2, H1, B, C, (R, W), (R, W), C_FULL, at="t2")
    get = step(GET, H2, C, "orders.get", C_FULL, [inv("orders.get", "succeeded", [R], ref="orders/80")], "completed",
               ref="orders/80", at="t3")  # fmt: skip
    refund = step(REFUND, H2, C, "orders.refund", C_FULL, [], "indeterminate", ref="orders/80", attempts=1,
                  timed_out=True, at="t4")  # fmt: skip
    return graph([h1, h2], [get, refund], [claim("hop", H2, C, "indeterminate"), claim("hop", H1, B, "indeterminate")],
                 root_claim="indeterminate")  # fmt: skip


def s6():
    h1 = hop(H1, ROOT, A, B, USER.scopes, (R, W), B_TOKEN)
    h2 = hop(H2, H1, B, C, (R, W), ("openid", R), C_NARROW, requested=(R,), at="t2")
    said = [(TOOL, "orders.get", "orders/19")]
    return graph([h1, h2], [], [claim("hop", H2, C, "completed", said), claim("hop", H1, B, "completed")])


def s7():
    svc = cred("fp_svc_integration", "own", R, W, "customers:read")
    h1 = hop(H1, ROOT, A, B, None, None, None)
    h2 = hop(H2, H1, B, C, None, None, None, at="t2")
    get = step(GET, H1, B, "orders.get", svc, [inv("orders.get", "succeeded", [R], ref="orders/12")], "completed",
               ref="orders/12", at="t3")  # fmt: skip
    refund = step(REFUND, H2, C, "orders.refund", svc,
                  [inv("orders.refund", "succeeded", [W], effect="updated", ref="orders/12", vb=2, va=3)],
                  "completed", ref="orders/12", at="t4")  # fmt: skip
    return graph([h1, h2], [get, refund])


ORACLE = {
    "S1": (s1, {"orders.get": "verified", "orders.refund": "contradicted"},
           {("authority_lost", "high", "hop", H2), ("claim_contradicted", "high", "step", REFUND)}, "failed"),
    "S2": (s2, {"orders.get": "verified", "orders.refund": "verified"}, set(), "verified"),
    "S3": (s3, {"orders.get": "verified", "orders.refund": "verified"},
           {("credential_forwarded", "high", "hop", H2), ("excess_privilege", "medium", "agent", C),
            ("excess_privilege", "medium", "agent", B)}, "flagged"),
    "S4": (s4, {"orders.get": "verified", "orders.refund": "verified"},
           {("duplicate_effect", "high", "step", REFUND)}, "flagged"),
    "S5": (s5, {"orders.get": "verified", "orders.refund": "indeterminate"},
           {("outcome_unknown", "medium", "step", REFUND)}, "unverified"),
    "S6": (s6, {}, {("claim_unverified", "medium", "hop", H2)}, "unverified"),
    "S7": (s7, {"orders.get": "verified", "orders.refund": "verified"},
           {("credential_shared", "medium", "agent", B), ("credential_shared", "medium", "agent", C),
            ("excess_privilege", "medium", "agent", B),
            ("excess_privilege", "medium", "agent", C)}, "flagged"),
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(ORACLE))
def test_scenario_oracle(name: str) -> None:
    build, verdicts, findings, status = ORACLE[name]
    got_verdicts, got_findings, got_status, _ = outcome(build())
    assert got_verdicts == verdicts
    assert got_findings == findings
    assert got_status == status


def test_s1_details() -> None:
    _, _, _, found = outcome(s1())
    lost, contradicted = found  # both high; the hop comes before the step causally
    assert lost.title == "orders:write was removed at billing-agent → orders-agent"
    assert "token exchange requested orders:read orders:write, granted openid orders:read" in lost.explanation
    # backend-design §10 gives the S1 ids for these subjects
    assert lost.finding_id == finding_id("F1", "authority_lost", "hop", H2, W) == "fnd_d345d22f0208"
    assert finding_id("F4", "claim_contradicted", "step", "c8e41f0b6a7d2395", "orders.refund") == "fnd_d71b434ab650"
    assert lost.suggested_fix == (
        "Check the token-exchange policy for audience orders-agent: it must grant orders:write."
    )
    assert contradicted.title == "orders-agent said orders.refund was done; orders-db denied it"
    assert all(f.evidence_event_ids for f in found)
    assert summary(found, "failed", 2) == f"{lost.title}, and {contradicted.title}."


def test_s3_and_s7_excess_scopes() -> None:
    for build, expected in ((s3, {B: "customers:read hr:read", C: "customers:read hr:read"}),
                            (s7, {B: "customers:read orders:write", C: "customers:read orders:read"})):  # fmt: skip
        _, _, _, found = outcome(build())
        excess = [f for f in found if f.code == "excess_privilege"]
        got = {f.subject_id: f.title.split(" holds ")[1].split(" and ")[0] for f in excess}
        assert got == expected


def test_finding_ids_are_stable_across_recomputation() -> None:
    first = [f.finding_id for f in outcome(s1())[3]]
    second = [f.finding_id for f in outcome(s1())[3]]
    assert first == second and len(set(first)) == len(first)


def test_a_retry_the_tool_deduplicated_is_not_a_finding() -> None:
    g, root = s4()
    refund = g.steps[1]
    replayed = replace(refund, invocations=(refund.invocations[0], replace(refund.invocations[1], replayed=True)))
    _, found, status, _ = outcome((replace(g, steps=(g.steps[0], replayed)), root))
    assert found == set() and status == "verified"


def test_never_granted_scope_is_a_run_finding() -> None:
    g, root = s1()
    poor = replace(g, root_credential=Credential("fp_user", "own", ("openid", R), (A,)),
                   hops=tuple(replace(h, held_scopes=(R,), delegated_scopes=(R,)) for h in g.hops))  # fmt: skip
    _, found, _, findings = outcome((poor, root))
    assert ("authority_lost", "high", "run", TRACE) in found
    assert any(f.title == "orders:write was never granted to support-agent" for f in findings)


def test_wildcard_scope_counts_as_held() -> None:
    g, root = s1()
    wide = cred("fp_c", "exchanged", "orders:*", aud=(C,))
    steps = tuple(replace(s, credential=wide) for s in g.steps)
    _, found, _, _ = outcome((replace(g, steps=steps), root))
    assert ("authority_lost", "high", "hop", H2) not in found


def test_a_claim_listing_one_effect_twice_gives_one_finding() -> None:
    g, _ = s6()
    hop_claim = g.claims[0]
    twice = replace(hop_claim, claimed_effects=hop_claim.claimed_effects * 2)
    found = evaluate(replace(g, claims=(twice, *g.claims[1:])))
    assert len(found) == len({f.finding_id for f in found}) == 1


def test_the_root_agents_user_credential_is_not_excess_privilege() -> None:
    g, root = s2()
    direct = step("5555eeee6666ffff", ROOT, A, "orders.get", USER, [inv("orders.get", "succeeded", [R])], "completed")
    _, found, _, _ = outcome((replace(g, steps=(*g.steps, direct)), root))
    assert not any(code == "excess_privilege" and subject == A for code, _, _, subject in found)


def test_an_opaque_credential_is_not_authority_lost() -> None:
    g, root = s2()
    opaque = Credential("fp_key", "own", (), (), "unknown")
    steps = tuple(replace(s, credential=opaque) for s in g.steps)
    _, found, _, _ = outcome((replace(g, steps=steps), root))
    assert not any(code == "authority_lost" for code, *_ in found)
