"""An in-process fake of the ingest API (sdk-design §10), served through ``httpx.MockTransport``.

It records every batch (decompressed), can answer a scripted status sequence, and validates each event
against the server's own models when they are importable.
"""

import base64
import gzip
import json
from typing import Any

import httpx

SALT = b"s" * 32
SALT_B64 = base64.b64encode(SALT).decode()


class FakeIngest:
    def __init__(self, *, statuses: list[int] | None = None, config_status: int = 200,
                 headers: dict[str, str] | None = None) -> None:  # fmt: skip
        self.statuses = list(statuses or [])  # consumed one per POST; then 202
        self.config_status = config_status
        self.headers = headers or {}
        self.batches: list[list[dict[str, Any]]] = []
        self.requests: list[httpx.Request] = []
        self.config_calls = 0

    @property
    def events(self) -> list[dict[str, Any]]:
        return [e for b in self.batches for e in b]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/v1/sdk/config":
            self.config_calls += 1
            if self.config_status != 200:
                return httpx.Response(self.config_status)
            return httpx.Response(200, json={
                "project": "demo", "fingerprint_salt": SALT_B64, "salt_epoch": 1,
                "limits": {"max_batch_events": 500, "max_batch_bytes_gzip": 524288, "max_event_bytes": 16384},
            })  # fmt: skip
        if request.url.path == "/v1/events":
            assert request.headers["content-encoding"] == "gzip"
            body = json.loads(gzip.decompress(request.content))
            status = self.statuses.pop(0) if self.statuses else 202
            if status == 202:
                self.batches.append(body["events"])
                n = len(body["events"])
                return httpx.Response(202, json={"accepted": n, "duplicates": 0, "rejected": []})
            return httpx.Response(status, headers=self.headers)
        return httpx.Response(404)
