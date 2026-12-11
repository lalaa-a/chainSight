"""Exporter: config fetch, resolution, batching, retry, drop counting, fail-open (sdk-design §6.4, §6.5)."""

import logging
from dataclasses import replace

import httpx
import pytest

from chainsight.core import config, guard
from chainsight.core.credential import Registry
from chainsight.core.emitter import Emitter
from chainsight.core.exporter import Exporter
from chainsight.core.fingerprint import Salt

from .fake_ingest import SALT, FakeIngest

TRACE, ROOT = "4bf92f3577b34da6a3ce929d0e0e4736", "00f067aa0ba902b7"


@pytest.fixture
def make():
    made: list[Exporter] = []

    def _make(fake: FakeIngest, **overrides) -> Exporter:
        cfg = replace(config.load(api_key="csk_agent_x", ingest_url="http://ingest"),
                      **{"flush_interval_s": 0.05, **overrides})  # fmt: skip
        exp = Exporter(cfg, "test", transport=fake.transport(), sleep=lambda s: sleeps.append(s))
        made.append(exp)
        return exp

    sleeps: list[float] = []
    _make.sleeps = sleeps
    yield _make
    for exp in made:
        exp.shutdown(0.5)


def run_started(emitter: Emitter, token: str = "token-1") -> dict:
    view = Registry().view(token)
    return emitter.emit("run.started", trace_id=TRACE, span_id=ROOT, parent_span_id=None, data={
        "principal_ref": view.principal() or "u_000000000001", "entry_operation": "orders.refund",
        "inbound_credential": view.event("own"),
    })  # fmt: skip


def test_events_are_sent_gzipped_with_fingerprints_resolved(make):
    fake = FakeIngest()
    exp = make(fake)
    e = run_started(Emitter("agent", "support-agent", exp), "secret-token")
    assert exp.flush(2)
    [sent] = fake.events
    from chainsight.core.fingerprint import digest

    assert sent["data"]["inbound_credential"]["fp"] == Salt(SALT, 1).fp(digest("secret-token"))
    assert sent["data"]["inbound_credential"]["salt_epoch"] == 1
    assert sent["event_id"] == e["event_id"] and sent["seq"] == 1
    assert all("secret-token" not in r.content.decode("latin-1") for r in fake.requests)
    assert fake.requests[-1].headers["authorization"] == "Bearer csk_agent_x"
    assert fake.config_calls == 1


def test_events_wait_until_the_salt_arrives(make):
    fake = FakeIngest(config_status=503)
    exp = make(fake)
    run_started(Emitter("agent", "a", exp))
    assert not exp.flush(0.3)
    assert fake.batches == [] and fake.config_calls >= 1
    fake.config_status = 200
    exp._config_next = 0  # skip the backoff wait
    assert exp.flush(2)
    assert len(fake.events) == 1


def test_batches_hold_at_most_500_events(make):
    fake = FakeIngest()
    exp = make(fake, flush_batch=500, flush_interval_s=60)  # only a full batch wakes the worker early
    em = Emitter("agent", "a", exp)
    for _ in range(1200):
        run_started(em)
    assert exp.flush(5)
    # The worker may send while events are still arriving, so the later split varies; the cap and order do not.
    assert len(fake.batches[0]) == 500 and max(len(b) for b in fake.batches) == 500
    assert [e["seq"] for e in fake.events] == list(range(1, 1201))


def test_full_queue_drops_oldest_and_reports_the_count(make):
    fake = FakeIngest(config_status=503)
    exp = make(fake, queue_max=10)
    em = Emitter("agent", "a", exp)
    for _ in range(15):
        run_started(em)
    assert exp.dropped == 5
    fake.config_status, exp._config_next = 200, 0
    assert exp.flush(2)
    assert [e["seq"] for e in fake.events] == list(range(6, 16))  # the oldest five went
    assert fake.requests[-1].headers["x-chainsight-dropped"] == "5"
    assert exp.dropped == 0  # reset once a batch is accepted


def test_retries_with_backoff_and_honours_retry_after(make):
    fake = FakeIngest(statuses=[503, 429], headers={"Retry-After": "3"})
    exp = make(fake)
    run_started(Emitter("agent", "a", exp))
    assert exp.flush(2)
    assert len(fake.batches) == 1
    assert len(make.sleeps) == 2 and make.sleeps[1] >= 3


def test_gives_up_after_six_attempts_and_counts_the_loss(make):
    fake = FakeIngest(statuses=[503] * 6)
    exp = make(fake)
    run_started(Emitter("agent", "a", exp))
    assert exp.flush(2)
    assert fake.batches == [] and exp.dropped == 1 and len(make.sleeps) == 5


@pytest.mark.parametrize("status", [400, 401, 403, 413])
def test_client_errors_drop_the_batch_without_retry(make, status):
    fake = FakeIngest(statuses=[status])
    exp = make(fake)
    run_started(Emitter("agent", "a", exp))
    assert exp.flush(2)
    assert make.sleeps == [] and exp.dropped == 1


def test_network_errors_never_reach_the_caller(make):
    def boom(request):
        raise httpx.ConnectError("down")

    exp = make(FakeIngest())
    exp._http._transport = httpx.MockTransport(boom)
    run_started(Emitter("agent", "a", exp))  # does not raise
    assert not exp.flush(0.2)


def test_oversized_events_are_dropped_and_counted(make):
    fake = FakeIngest()
    exp = make(fake)
    em = Emitter("agent", "a", exp)
    em.emit("claim.reported", trace_id=TRACE, span_id=ROOT, parent_span_id=None, data={"pad": "x" * 20_000})
    run_started(em)
    assert exp.flush(2)
    assert len(fake.events) == 1 and fake.requests[-1].headers["x-chainsight-dropped"] == "1"


def test_fail_open_logs_once_and_strict_mode_raises(monkeypatch, caplog):
    @guard.fail_open(default="noop")
    def broken():
        raise RuntimeError("bug")

    with caplog.at_level(logging.WARNING, logger="chainsight"):
        assert broken() == "noop" and broken() == "noop"
    assert sum("broken" in r.message for r in caplog.records) == 1
    monkeypatch.setenv("CHAINSIGHT_STRICT", "1")
    with pytest.raises(RuntimeError):
        broken()


async def test_fail_open_wraps_coroutines():
    @guard.fail_open(default=list)
    async def broken():
        raise ValueError("x")

    assert await broken() == []


def test_config_reads_environment_and_arguments_win(monkeypatch):
    monkeypatch.setenv("CHAINSIGHT_API_KEY", "env-key")
    monkeypatch.setenv("CHAINSIGHT_INGEST_URL", "http://env/")
    monkeypatch.setenv("CHAINSIGHT_FLUSH_BATCH", "9999")
    monkeypatch.setenv("CHAINSIGHT_DISABLED", "1")
    cfg = config.load()
    assert (cfg.api_key, cfg.ingest_url, cfg.flush_batch, cfg.disabled) == ("env-key", "http://env", 500, True)
    assert config.load(api_key="arg", disabled=False).api_key == "arg"


def test_core_envelope_and_credential_pass_the_server_model():
    from .contract import validate

    em = Emitter("agent", "support-agent", type("Sink", (), {"enqueue": lambda self, e: None})())
    wire = validate(run_started(em))
    assert wire["data"]["inbound_credential"]["fp"].startswith("fp_")
    assert wire["emitter"]["sdk"].startswith("chainsight-python/")


def test_a_batch_rejected_in_full_keeps_the_dropped_count(make):
    fake = FakeIngest()
    exp = make(fake)
    exp.dropped = 4
    orig = fake._handle

    def reject_all(request):
        r = orig(request)
        if request.url.path == "/v1/events":
            fake.batches.pop()
            return httpx.Response(202, json={"accepted": 0, "duplicates": 0, "rejected": [{"index": 0, "reason": "x"}]})
        return r

    exp._http._transport = httpx.MockTransport(reject_all)
    run_started(Emitter("agent", "a", exp))
    assert exp.flush(2)
    assert exp.dropped == 4


def test_unencodable_events_are_dropped_and_counted(make):
    fake = FakeIngest()
    exp = make(fake)
    em = Emitter("agent", "a", exp)
    em.emit("claim.reported", trace_id=TRACE, span_id=ROOT, parent_span_id=None, data={"bad": object()})
    run_started(em)
    assert exp.flush(2)
    assert len(fake.events) == 1 and exp.dropped == 0  # counted, then reported and reset by the 202


def test_server_limits_are_clamped():
    from chainsight.core.exporter import _parse_config

    from .fake_ingest import SALT_B64

    cfg = _parse_config({"fingerprint_salt": SALT_B64, "salt_epoch": 1, "limits": {"max_batch_events": 0}})
    assert cfg.max_batch_events == 1


@pytest.mark.skipif(not hasattr(__import__("os"), "fork"), reason="needs fork")
def test_a_forked_child_exports_with_its_own_instance(make):
    import os
    import warnings

    fake = FakeIngest()
    exp = make(fake)
    em = Emitter("agent", "a", exp)
    run_started(em)
    assert exp.flush(2)
    parent_instance = em.instance_id
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # fork with threads: what prefork servers do
        pid = os.fork()
    if pid == 0:  # child: fresh thread, fresh instance, seq from 1
        ok = em.instance_id != parent_instance and run_started(em)["seq"] == 1 and exp.flush(2)
        ok = ok and fake.events[-1]["emitter"]["instance_id"] == em.instance_id
        os._exit(0 if ok else 1)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 0
