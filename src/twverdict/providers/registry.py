"""Builds the runtime objects for every configured model.

Connection handling (this is the important part):
  * exactly ONE ``httpx.Client`` per distinct endpoint origin (scheme://host:port),
  * its connection pool is sized to the worker count,
  * it is shared by every thread, record and judge for the whole run,
so keep-alive connections are reused instead of re-handshaking per request.
Several API keys for the same URL share that one client; auth is applied per request.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import httpx

from twverdict.config.schema import ModelConfig, SuiteConfig
from twverdict.config.secrets import EnvResolver, SecretResolver
from twverdict.providers.adapters import Adapter, build_adapter
from twverdict.providers.auth import build_auth
from twverdict.providers.pool import Endpoint, EndpointPool


@dataclass
class ModelRuntime:
    name: str
    config: ModelConfig
    adapter: Adapter
    pool: EndpointPool
    semaphore: threading.BoundedSemaphore
    concurrency: int


class Registry:
    def __init__(self, models: dict[str, ModelRuntime], clients: dict[str, httpx.Client]):
        self.models = models
        self._clients = clients

    def __getitem__(self, name: str) -> ModelRuntime:
        return self.models[name]

    @property
    def client_count(self) -> int:
        return len([k for k in self._clients if not k.startswith("__")])

    def endpoint_usage(self) -> list[dict[str, object]]:
        usage: list[dict[str, object]] = []
        for name, runtime in self.models.items():
            for row in runtime.pool.usage():
                usage.append({"model": name, **row})
        return usage

    def close(self) -> None:
        for client in self._clients.values():
            client.close()

    def __enter__(self) -> Registry:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _origin(url: str) -> str:
    u = httpx.URL(url)
    return f"{u.scheme}://{u.host}:{u.port or (443 if u.scheme == 'https' else 80)}"


def build_registry(
    config: SuiteConfig,
    model_names: list[str] | None = None,
    *,
    workers: int | None = None,
    resolver: SecretResolver | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Registry:
    """Build clients, auth and endpoint pools for ``model_names`` (default: all models).

    ``transport`` is injected by tests (``httpx.MockTransport``) so nothing hits a network.
    """
    resolver = resolver or EnvResolver()
    workers = workers or config.execution.workers
    names = model_names or list(config.models)
    clients: dict[str, httpx.Client] = {}

    def client_for(url: str, timeout: float) -> httpx.Client:
        key = _origin(url)
        if key not in clients:
            limits = httpx.Limits(max_connections=workers, max_keepalive_connections=workers)
            clients[key] = httpx.Client(
                limits=limits,
                timeout=httpx.Timeout(timeout, connect=min(10.0, timeout)),
                transport=transport,
                headers={"User-Agent": "twverdict"},
            )
        return clients[key]

    token_client = httpx.Client(timeout=30.0, transport=transport)
    clients["__oauth_tokens__"] = token_client

    models: dict[str, ModelRuntime] = {}
    for name in names:
        mc = config.models[name]
        endpoints = []
        for i, ec in enumerate(mc.endpoints):
            endpoint_id = f"{name}/{ec.name or i}"
            endpoints.append(
                Endpoint(
                    endpoint_id,
                    ec,
                    build_auth(ec.auth, resolver, token_client),
                    client_for(ec.url, mc.timeout),
                )
            )
        concurrency = min(mc.concurrency or workers, workers)
        models[name] = ModelRuntime(
            name=name,
            config=mc,
            adapter=build_adapter(mc),
            pool=EndpointPool(name, endpoints),
            semaphore=threading.BoundedSemaphore(concurrency),
            concurrency=concurrency,
        )
    return Registry(models, clients)
