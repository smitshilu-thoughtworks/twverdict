"""Auth strategies, each an ``httpx.Auth``.

Using ``httpx.Auth`` means every strategy sees the *final* request (needed for
SigV4 signing over the exact body) and can re-send once after a 401 (needed for
OAuth2 token refresh). Secrets are resolved here, at construction time, through
the ``SecretResolver`` - never earlier, so config objects stay secret-free.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Generator

import httpx

from twverdict.config import schema
from twverdict.config.secrets import SecretResolver, interpolate


class BearerTokenAuth(httpx.Auth):
    def __init__(self, token: str):
        self._token = token

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


class HeaderKeyAuth(httpx.Auth):
    def __init__(self, header: str, key: str, prefix: str = ""):
        self._header, self._value = header, f"{prefix}{key}"

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers[self._header] = self._value
        yield request


class QueryKeyAuth(httpx.Auth):
    def __init__(self, param: str, key: str):
        self._param, self._key = param, key

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.url = request.url.copy_merge_params({self._param: self._key})
        yield request


class StaticHeaderAuth(httpx.Auth):
    def __init__(self, headers: dict[str, str]):
        self._headers = headers

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers.update(self._headers)
        yield request


class NoopAuth(httpx.Auth):
    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        yield request


class ClientCredentialsAuth(httpx.Auth):
    """OAuth2 client-credentials (Azure AD / Entra ID and generic IdPs).

    The token is cached and shared by all threads using this endpoint; it is
    refreshed 60s before expiry, and once more if the API answers 401.
    """

    REFRESH_MARGIN = 60.0

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        scope: str,
        token_client: httpx.Client,
    ):
        self._token_url = token_url
        self._client_id = client_id
        self._client_secret = client_secret
        self._scope = scope
        self._client = token_client
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def _fetch(self) -> None:
        resp = self._client.post(
            self._token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "scope": self._scope,
            },
        )
        if resp.status_code != 200:
            raise httpx.HTTPStatusError(
                f"token endpoint returned {resp.status_code}", request=resp.request, response=resp
            )
        body = resp.json()
        self._token = body["access_token"]
        self._expires_at = time.monotonic() + float(body.get("expires_in", 3600))

    def token(self, force: bool = False) -> str:
        with self._lock:
            stale = time.monotonic() >= self._expires_at - self.REFRESH_MARGIN
            if force or self._token is None or stale:
                self._fetch()
            assert self._token is not None
            return self._token

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Authorization"] = f"Bearer {self.token()}"
        response = yield request
        if response.status_code == 401:
            request.headers["Authorization"] = f"Bearer {self.token(force=True)}"
            yield request


class AwsSigV4Auth(httpx.Auth):
    """AWS Signature V4 using botocore (install with ``pip install twverdict[aws]``)."""

    requires_request_body = True

    def __init__(
        self,
        region: str,
        service: str,
        access_key_id: str | None,
        secret_access_key: str | None,
        session_token: str | None,
    ):
        try:
            from botocore.auth import SigV4Auth
            from botocore.credentials import Credentials
            from botocore.session import Session
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise RuntimeError(
                "auth type 'sigv4' needs botocore: pip install 'twverdict[aws]'"
            ) from exc

        if access_key_id and secret_access_key:
            creds = Credentials(access_key_id, secret_access_key, session_token)
        else:
            creds = Session().get_credentials()
            if creds is None:
                raise RuntimeError("sigv4: no AWS credentials found in config or environment")
        self._signer = SigV4Auth(creds, service, region)
        self._lock = threading.Lock()

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        from botocore.awsrequest import AWSRequest

        aws_request = AWSRequest(
            method=request.method,
            url=str(request.url),
            data=request.content,
            headers={"Content-Type": request.headers.get("Content-Type", "application/json")},
        )
        with self._lock:  # botocore credential refresh is not guaranteed thread-safe
            self._signer.add_auth(aws_request)
        for key, value in aws_request.headers.items():
            request.headers[key] = value
        yield request


def build_auth(
    cfg: schema.AuthConfig, resolver: SecretResolver, token_client: httpx.Client
) -> httpx.Auth:
    """Turn an auth config block into an ``httpx.Auth``, resolving ${VAR} secrets."""

    def r(value: str | None) -> str | None:
        return interpolate(value, resolver) if value is not None else None

    match cfg:
        case schema.BearerAuth():
            return BearerTokenAuth(r(cfg.token) or "")
        case schema.ApiKeyHeaderAuth():
            return HeaderKeyAuth(cfg.header, r(cfg.key) or "", cfg.prefix)
        case schema.QueryParamAuth():
            return QueryKeyAuth(cfg.param, r(cfg.key) or "")
        case schema.BasicAuth():
            return httpx.BasicAuth(r(cfg.username) or "", r(cfg.password) or "")
        case schema.SigV4Auth():
            return AwsSigV4Auth(
                cfg.region,
                cfg.service,
                r(cfg.access_key_id),
                r(cfg.secret_access_key),
                r(cfg.session_token),
            )
        case schema.OAuth2ClientCredentialsAuth():
            return ClientCredentialsAuth(
                cfg.resolved_token_url(),
                r(cfg.client_id) or "",
                r(cfg.client_secret) or "",
                cfg.scope,
                token_client,
            )
        case schema.StaticHeadersAuth():
            return StaticHeaderAuth({k: r(v) or "" for k, v in cfg.headers.items()})
        case schema.NoAuth():
            return NoopAuth()
    raise ValueError(f"unsupported auth config: {cfg!r}")  # pragma: no cover
