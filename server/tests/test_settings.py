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
