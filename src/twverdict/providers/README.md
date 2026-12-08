# `providers/`: talking to model endpoints

Everything needed to send one request to one endpoint. There is no retry logic here
(that is `execution/caller.py`) and no knowledge of records or judges.

| File | Contents |
|---|---|
| `auth.py` | One `httpx.Auth` per auth type: bearer, API-key header, query param, basic, AWS SigV4 (botocore), OAuth2 / Azure AD client credentials (cached token, refreshed before expiry and on 401), static headers, none. `build_auth()` resolves `${VAR}` secrets, and is the only place that does. |
| `adapters/` | Request/response shapes per provider, behind one interface. |
| `pool.py` | `Endpoint` (url + auth + shared client + usage stats) and `EndpointPool`: round-robin rotation, 429 cooldown, 401/403 disable, `NoUsableEndpointError` when every endpoint is dead, per-endpoint usage for the run summary. |
| `registry.py` | `build_registry()` builds a `ModelRuntime` (adapter, pool, per-model semaphore) for each model used by the run. |

## Connection handling

`registry.py` creates **exactly one `httpx.Client` per endpoint origin**
(scheme://host:port), with `Limits(max_connections=workers, max_keepalive_connections=workers)`,
shared by every thread for the whole run. Several keys for the same URL share that client,
and auth is applied per request (`client.send(request, auth=endpoint.auth)`). Do not create
clients anywhere else.

Tests inject `httpx.MockTransport` through `build_registry(transport=...)`.
