"""Mock token service: sign-in, RFC 8693 token exchange and one shared service account.

Not an identity provider: it has no client authentication and the tokens are worthless outside the demo. Its
policy is per resource, so that order 42's exchange can drop ``orders:write`` the way a misconfigured policy does.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from .scenarios import BY_ORDER, READ, WRITE

EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
IDENTITY = {"openid"}  # says who the user is, not what the holder may do
TTL_S = 3600


class Login(BaseModel):
    user: str
    scopes: list[str]


def create_app() -> FastAPI:
    app = FastAPI(title="Demo token service")
    secret = secrets.token_bytes(32)
    issued: dict[str, dict[str, Any]] = {}

    def issue(claims: dict[str, Any]) -> str:
        now = int(time.time())
        claims = {**claims, "iat": now, "exp": now + TTL_S, "jti": secrets.token_hex(8)}
        head, body = (_b64(json.dumps(part, separators=(",", ":")).encode())
                      for part in ({"alg": "HS256", "typ": "JWT"}, claims))  # fmt: skip
        signature = _b64(hmac.digest(secret, f"{head}.{body}".encode(), hashlib.sha256))
        token = f"{head}.{body}.{signature}"
        issued[token] = claims
        return token

    service_account = issue({"sub": "svc-integration", "aud": "orders-db", "scope": f"{READ} {WRITE} customers:read"})

    @app.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/login")
    async def login(body: Login) -> dict[str, str]:
        return {"access_token": issue({"sub": body.user, "aud": "support-agent", "scope": " ".join(body.scopes)})}

    @app.post("/token")
    async def exchange(request: Request) -> dict[str, Any]:
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        if form.get("grant_type") != EXCHANGE:
            raise HTTPException(400, "unsupported_grant_type")
        subject = issued.get(form.get("subject_token", ""))
        audience, actor = form.get("audience"), form.get("client_id")
        if subject is None or subject["exp"] < time.time() or not audience or not actor:
            raise HTTPException(400, "invalid_request")
        requested = form.get("scope", "").split()
        granted = _policy(audience, form.get("resource", ""), requested)
        held = set(subject["scope"].split()) | IDENTITY
        scope = " ".join(s for s in granted if s in held)  # never more than the subject token allows
        act = {"sub": actor, **({"act": subject["act"]} if "act" in subject else {})}
        token = issue({"sub": subject["sub"], "aud": audience, "scope": scope, "act": act})
        return {"access_token": token, "issued_token_type": ACCESS_TOKEN, "token_type": "Bearer",
                "expires_in": TTL_S, "scope": scope}  # fmt: skip

    @app.get("/service-accounts/svc-integration")
    async def shared() -> dict[str, str]:
        return {"access_token": service_account}  # the same key for everyone who asks: that is the S7 mistake

    return app


def _policy(audience: str, resource: str, requested: list[str]) -> list[str]:
    order = resource.removeprefix("orders/")
    scenario = BY_ORDER.get(int(order)) if order.isdecimal() else None
    if scenario is not None and scenario.orders_grant is not None and audience == "orders-agent":
        return list(scenario.orders_grant)
    return requested


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
