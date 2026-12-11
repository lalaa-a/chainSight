import pytest
from pydantic import ValidationError

from chainsight_server.settings import Settings


def test_allowed_origins_are_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAINSIGHT_ALLOWED_ORIGINS", "http://a.test, http://b.test,")
    assert Settings().allowed_origins == ["http://a.test", "http://b.test"]  # type: ignore[call-arg]


def test_defaults_match_backend_design(monkeypatch: pytest.MonkeyPatch) -> None:
    s = Settings()  # type: ignore[call-arg]
    assert (s.settle_quiet_s, s.settle_max_age_s, s.job_lease_s, s.job_max_attempts) == (120, 900, 120, 5)
    assert (s.max_batch_bytes_gzip, s.max_batch_bytes_raw) == (524288, 4194304)
    assert (s.default_retention_days, s.default_settle_after_s) == (14, 10)


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHAINSIGHT_DATABASE_URL")
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]


def test_trusted_proxies_take_addresses_and_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAINSIGHT_TRUSTED_PROXY_IPS", "10.0.0.5, 172.30.0.0/24, fd00::/8")
    assert Settings().trusted_proxy_ips == ["10.0.0.5", "172.30.0.0/24", "fd00::/8"]  # type: ignore[call-arg]


@pytest.mark.parametrize("bad", ["proxy.internal", "10.0.0.0/33", "10.0.0.300"])
def test_a_bad_trusted_proxy_stops_startup(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("CHAINSIGHT_TRUSTED_PROXY_IPS", bad)
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("peer", "trusted"),
    [
        ("10.0.0.5", True),  # exact address
        ("172.30.0.17", True),  # inside the range
        ("172.30.1.17", False),  # outside it
        ("fd12::1", True),
        ("::1", False),  # other family, other address
        ("", False),  # no peer
        ("testclient", False),  # not an address
    ],
)
def test_client_ip_trusts_peers_in_listed_ranges(peer: str, trusted: bool) -> None:
    from chainsight_server.api.deps import _trusted

    assert _trusted(peer, ["10.0.0.5", "172.30.0.0/24", "fd00::/8"]) is trusted


@pytest.mark.parametrize(
    ("peer", "header", "expected"),
    [
        ("172.30.0.17", "203.0.113.9, 198.51.100.4", "198.51.100.4"),  # trusted: last entry
        ("172.30.0.17", "not-an-ip", "172.30.0.17"),  # trusted but unreadable: the peer
        ("192.0.2.1", "198.51.100.4", "192.0.2.1"),  # untrusted: header ignored
    ],
)
def test_client_ip_reads_forwarded_for_only_from_a_trusted_peer(peer: str, header: str, expected: str) -> None:
    from types import SimpleNamespace

    from starlette.requests import Request

    from chainsight_server.api.deps import client_ip

    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(trusted_proxy_ips=["172.30.0.0/24"])))
    scope = {
        "type": "http",
        "headers": [(b"x-forwarded-for", header.encode())],
        "client": (peer, 1234),
        "app": app,
    }
    assert client_ip(Request(scope)) == expected
