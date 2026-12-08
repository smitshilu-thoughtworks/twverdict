"""Suite config schema (pydantic v2).

The common case is short: ``suite``, ``labels``, ``data``, one entry under
``models`` and a ``prompt``. Everything else has defaults. Unknown keys are
rejected so typos surface as errors instead of silently doing nothing.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from twverdict.config.secrets import is_placeholder


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _require_placeholder(value: str | None, field: str) -> str | None:
    if value is not None and not is_placeholder(value):
        raise ValueError(
            f"'{field}' must be an environment reference like ${{MY_SECRET}}; "
            "secrets are never allowed inline in config"
        )
    return value


# --------------------------------------------------------------------------- auth


class BearerAuth(Strict):
    type: Literal["bearer"]
    token: str

    @field_validator("token")
    @classmethod
    def _secret(cls, v: str) -> str:
        return _require_placeholder(v, "token")  # type: ignore[return-value]


class ApiKeyHeaderAuth(Strict):
    type: Literal["api_key_header"]
    key: str
    header: str = "x-api-key"
    prefix: str = ""

    @field_validator("key")
    @classmethod
    def _secret(cls, v: str) -> str:
        return _require_placeholder(v, "key")  # type: ignore[return-value]


class QueryParamAuth(Strict):
    type: Literal["query_param"]
    key: str
    param: str = "api_key"

    @field_validator("key")
    @classmethod
    def _secret(cls, v: str) -> str:
        return _require_placeholder(v, "key")  # type: ignore[return-value]


class BasicAuth(Strict):
    type: Literal["basic"]
    username: str
    password: str

    @field_validator("password")
    @classmethod
    def _secret(cls, v: str) -> str:
        return _require_placeholder(v, "password")  # type: ignore[return-value]


class SigV4Auth(Strict):
    """AWS SigV4 signing (Bedrock). Keys may be omitted to use the standard
    AWS credential chain (env vars such as AWS_ACCESS_KEY_ID, or an instance role)."""

    type: Literal["sigv4"]
    region: str
    service: str = "bedrock"
    access_key_id: str | None = None
    secret_access_key: str | None = None
    session_token: str | None = None

    @field_validator("access_key_id", "secret_access_key", "session_token")
    @classmethod
    def _secret(cls, v: str | None, info: Any) -> str | None:
        return _require_placeholder(v, info.field_name)


class OAuth2ClientCredentialsAuth(Strict):
    """Azure AD (Entra ID) or any OAuth2 client-credentials token endpoint.
    Tokens are cached and refreshed shortly before they expire."""

    type: Literal["azure_ad", "oauth2_client_credentials"]
    client_id: str
    client_secret: str
    tenant_id: str | None = None
    token_url: str | None = None
    scope: str = "https://cognitiveservices.azure.com/.default"

    @field_validator("client_secret")
    @classmethod
    def _secret(cls, v: str) -> str:
        return _require_placeholder(v, "client_secret")  # type: ignore[return-value]

    @model_validator(mode="after")
    def _token_url(self) -> OAuth2ClientCredentialsAuth:
        if not self.token_url and not self.tenant_id:
            raise ValueError("set either 'tenant_id' (Azure AD) or 'token_url'")
        return self

    def resolved_token_url(self) -> str:
        if self.token_url:
            return self.token_url
        return f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token"


class StaticHeadersAuth(Strict):
    """Arbitrary static headers. Values may contain ${VAR} references."""

    type: Literal["headers"]
    headers: dict[str, str]


class NoAuth(Strict):
    type: Literal["none"]


AuthConfig = Annotated[
    BearerAuth
    | ApiKeyHeaderAuth
    | QueryParamAuth
    | BasicAuth
    | SigV4Auth
    | OAuth2ClientCredentialsAuth
    | StaticHeadersAuth
    | NoAuth,
    Field(discriminator="type"),
]

AUTH_TYPES = [
    "bearer",
    "api_key_header",
    "query_param",
    "basic",
    "sigv4",
    "azure_ad",
    "oauth2_client_credentials",
    "headers",
    "none",
]


# ---------------------------------------------------------------------- providers


class EndpointConfig(Strict):
    url: str
    auth: AuthConfig = Field(default_factory=lambda: NoAuth(type="none"))
    headers: dict[str, str] = Field(default_factory=dict)
    name: str | None = None
    # Azure OpenAI only
    deployment: str | None = None
    api_version: str | None = None


class PriceConfig(Strict):
    input_per_1m: float = 0.0
    output_per_1m: float = 0.0


class GenericRequestConfig(Strict):
    path: str = ""
    method: Literal["POST", "PUT", "GET"] = "POST"
    body: Any = None


class GenericResponseConfig(Strict):
    text: str
    tokens_in: str | None = None
    tokens_out: str | None = None


class GenericAdapterConfig(Strict):
    request: GenericRequestConfig = Field(default_factory=GenericRequestConfig)
    response: GenericResponseConfig


ProviderName = Literal["openai", "anthropic", "bedrock", "azure_openai", "generic"]


class ModelConfig(Strict):
    provider: ProviderName
    model: str = ""
    endpoints: list[EndpointConfig] = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    price: PriceConfig = Field(default_factory=PriceConfig)
    concurrency: int | None = Field(default=None, ge=1)
    timeout: float = Field(default=60.0, gt=0)
    generic: GenericAdapterConfig | None = None

    @model_validator(mode="after")
    def _check(self) -> ModelConfig:
        if self.provider == "generic" and self.generic is None:
            raise ValueError("provider 'generic' requires a 'generic' block (request/response)")
        if self.provider != "generic" and not self.model:
            raise ValueError(f"provider '{self.provider}' requires 'model'")
        return self


# --------------------------------------------------------------------- data/prompt


class DataConfig(Strict):
    path: str | None = None
    from_run: str | None = None
    format: Literal["auto", "jsonl", "json", "csv"] = "auto"
    id_field: str = "id"
    input_field: str | list[str] = "text"
    label_field: str | None = None
    prediction_field: str | None = None
    limit: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _source(self) -> DataConfig:
        if bool(self.path) == bool(self.from_run):
            raise ValueError("set exactly one of 'path' or 'from_run'")
        return self

    @property
    def input_fields(self) -> list[str]:
        return [self.input_field] if isinstance(self.input_field, str) else list(self.input_field)


class PromptConfig(Strict):
    template: str | None = None
    template_file: str | None = None
    system: str | None = None
    system_file: str | None = None

    @model_validator(mode="after")
    def _one(self) -> PromptConfig:
        if bool(self.template) == bool(self.template_file):
            raise ValueError("set exactly one of 'template' or 'template_file'")
        if self.system and self.system_file:
            raise ValueError("set at most one of 'system' or 'system_file'")
        return self


class ParseConfig(Strict):
    mode: Literal["auto", "json", "label", "regex"] = "auto"
    json_field: str = "label"
    reasoning_field: str = "reasoning"
    regex: str | None = None
    case_sensitive: bool = False

    @model_validator(mode="after")
    def _regex(self) -> ParseConfig:
        if self.mode == "regex" and not self.regex:
            raise ValueError("parse mode 'regex' requires 'regex'")
        return self


# ------------------------------------------------------------------- panel/target


class TargetConfig(Strict):
    """What eval calls. ``type: llm`` renders the prompt template and calls a model.
    A ``generic`` provider model can point at your own service through the same path."""

    type: Literal["llm"] = "llm"
    model: str
    params: dict[str, Any] = Field(default_factory=dict)


class PanelMember(Strict):
    model: str
    repeats: int = Field(default=1, ge=1)
    temperatures: list[float] | None = None
    seeds: list[int] | Literal["auto"] | None = None
    base_seed: int = 1
    params: dict[str, Any] = Field(default_factory=dict)


class FractionAgreement(Strict):
    fraction: float = Field(gt=0, le=1)


Agreement = Literal["unanimous", "majority"] | FractionAgreement


# ---------------------------------------------------------------- gates/run/misc


class GatesConfig(Strict):
    min_accuracy: float | None = Field(default=None, ge=0, le=1)
    min_macro_f1: float | None = Field(default=None, ge=0, le=1)
    min_coverage: float | None = Field(default=None, ge=0, le=1)
    max_parse_failure_rate: float | None = Field(default=None, ge=0, le=1)
    max_accuracy_drop: float | None = Field(
        default=None, ge=0, le=1, description="Allowed drop vs baseline, in absolute points (0.02 = 2pp)"
    )
    max_macro_f1_drop: float | None = Field(default=None, ge=0, le=1)


class RedactConfig(Strict):
    fields: list[str] = Field(default_factory=list)
    patterns: list[str] = Field(default_factory=list)
    replacement: str = "[REDACTED]"


class StorageConfig(Strict):
    path: str = ".twverdict"


class RetryConfig(Strict):
    max_attempts: int = Field(default=5, ge=1)
    base_delay: float = Field(default=1.0, ge=0)
    max_delay: float = Field(default=30.0, ge=0)


class ExecutionConfig(Strict):
    workers: int = Field(default=16, ge=1)
    cache: bool = True
    retry: RetryConfig = Field(default_factory=RetryConfig)


class SuiteConfig(Strict):
    suite: str = Field(min_length=1)
    labels: list[str] = Field(min_length=2)
    data: DataConfig
    models: dict[str, ModelConfig] = Field(min_length=1)
    prompt: PromptConfig
    parse: ParseConfig = Field(default_factory=ParseConfig)
    target: TargetConfig | None = None
    panel: list[PanelMember] | None = None
    agreement: Agreement = "unanimous"
    baseline: str | None = None
    gates: GatesConfig = Field(default_factory=GatesConfig)
    redact: RedactConfig = Field(default_factory=RedactConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)

    @model_validator(mode="before")
    @classmethod
    def _empty_sections(cls, data: Any) -> Any:
        # A section whose keys are all commented out parses as null: treat it as empty.
        if isinstance(data, dict):
            for key in ("parse", "gates", "redact", "storage", "execution"):
                if key in data and data[key] is None:
                    data = {**data, key: {}}
        return data

    @field_validator("labels")
    @classmethod
    def _unique_labels(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            dupes = sorted({x for x in v if v.count(x) > 1})
            raise ValueError(f"duplicate labels: {dupes}")
        return v

    @field_validator("agreement", mode="before")
    @classmethod
    def _agreement_shorthand(cls, v: Any) -> Any:
        # Accept `agreement: 0.8` as shorthand for `agreement: {fraction: 0.8}`.
        if isinstance(v, int | float) and not isinstance(v, bool):
            return {"fraction": v}
        return v

    @model_validator(mode="after")
    def _references(self) -> SuiteConfig:
        names = set(self.models)
        if self.target and self.target.model not in names:
            raise ValueError(f"target.model '{self.target.model}' is not defined under 'models'")
        for i, member in enumerate(self.panel or []):
            if member.model not in names:
                raise ValueError(f"panel[{i}].model '{member.model}' is not defined under 'models'")
        return self

    # Convenience accessors used by the commands -----------------------------

    def resolved_target(self) -> TargetConfig:
        if self.target:
            return self.target
        if len(self.models) == 1:
            return TargetConfig(model=next(iter(self.models)))
        raise ValueError("'target' is required when more than one model is defined")

    def resolved_panel(self) -> list[PanelMember]:
        if self.panel:
            return self.panel
        return [PanelMember(model=name) for name in self.models]


# Keys that do not change what a run produces, so they are excluded from the config hash.
NON_OUTPUT_KEYS = {"execution", "storage", "baseline", "gates"}
