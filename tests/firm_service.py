"""A stand-in for the firm's sign-in service, for tests: it signs real tokens with its own key and answers the
app's calls without a network. What it says can be changed to act out a wrong or hostile service."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
from joserfc import jwt
from joserfc.jwk import RSAKey

ISSUER = "https://signin.firm.com"
SECRET = "the-secret-IT-gave-us"
FIELDS = {"app_address": "http://localhost:8100", "service_address": f"{ISSUER}/.well-known/openid-configuration",
          "client_id": "xbrl-agent", "email_domains": "firm.com, group.firm.com"}


def _part(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class FirmService:
    def __init__(self, issuer: str = ISSUER) -> None:
        self.issuer = issuer
        self.key = RSAKey.generate_key(2048, {"kid": "one", "use": "sig"})
        self.description: dict = {}        # what to say differently about itself
        self.claims: dict = {}             # what to say differently about the person; None leaves a claim out
        self.sign_with = None              # another key, or ("none" | "HS256")
        self.down = False
        self.calls: list[httpx.Request] = []
        self._codes: dict[str, dict] = {}

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._answer), follow_redirects=False)

    def authorize(self, address: str, email: str, subject: str = "") -> dict:
        """The person logs in on the firm's page. What the browser brings back to the app."""
        asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
        assert asked["response_type"] == "code" and asked["code_challenge_method"] == "S256"
        code = f"code-{len(self._codes)}"
        self._codes[code] = {**asked, "email": email, "sub": subject or f"id-of-{email}"}
        return {"state": asked["state"], "code": code}

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.down:
            raise httpx.ConnectError("no route", request=request)
        path = request.url.path
        if path.endswith("/openid-configuration"):
            return httpx.Response(200, json={
                "issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token", "jwks_uri": f"{self.issuer}/keys",
                "token_endpoint_auth_methods_supported": ["client_secret_basic"], **self.description})
        if path == "/keys":
            return httpx.Response(200, json={"keys": [self.key.as_dict(private=False)]})
        return self._token(request)

    def _token(self, request: httpx.Request) -> httpx.Response:
        sent = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        basic = base64.b64encode(f"xbrl-agent:{SECRET}".encode()).decode()
        in_body = (sent.get("client_id"), sent.get("client_secret")) == ("xbrl-agent", SECRET)
        by_post = "client_secret_post" in str(self.description.get("token_endpoint_auth_methods_supported"))
        if not (in_body if by_post else request.headers.get("authorization") == f"Basic {basic}"):
            return httpx.Response(401, json={"error": "invalid_client"})
        asked = self._codes.pop(sent["code"], None)
        proof = _part(hashlib.sha256(sent["code_verifier"].encode()).digest())
        if asked is None or proof != asked["code_challenge"] or sent["redirect_uri"] != asked["redirect_uri"]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": asked["client_id"], "sub": asked["sub"], "nonce": asked["nonce"],
                  "iat": now, "exp": now + 300, "email": asked["email"], "email_verified": True, **self.claims}
        claims = {name: value for name, value in claims.items() if value is not None}
        return httpx.Response(200, json={"id_token": self._signed(claims), "access_token": "an-access-token"})

    def _signed(self, claims: dict) -> str:
        if self.sign_with in ("none", "HS256"):   # HS256: the public key used as a shared secret
            head = {"alg": self.sign_with, "kid": self.key.kid}
            said = f"{_part(json.dumps(head).encode())}.{_part(json.dumps(claims).encode())}"
            proof = hmac.digest(self.key.as_pem(private=False), said.encode(), "sha256")
            return f"{said}.{_part(proof) if self.sign_with == 'HS256' else ''}"
        key = self.sign_with or self.key
        return jwt.encode({"alg": "RS256", "kid": key.kid}, claims, key)
