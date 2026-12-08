"""Config-driven adapter for any JSON-over-HTTP endpoint, including your own service.

Request body is a template: string values are rendered with Jinja2 using
``prompt``, ``system``, ``model`` and ``params``. A string that is *exactly* one
expression, e.g. ``"{{ params }}"`` or ``"{{ params.temperature }}"``, is replaced
by the raw value (keeping numbers, lists and objects as JSON types).

Response fields are extracted with JSONPath, e.g. ``$.choices[0].text``.
"""

from __future__ import annotations

import re
from typing import Any

from jinja2 import Environment, StrictUndefined
from jsonpath_ng import parse as jsonpath_parse

from twverdict.config.schema import EndpointConfig, ModelConfig
from twverdict.providers.adapters.base import (
    BaseAdapter,
    ChatPrompt,
    Completion,
    RequestSpec,
    ResponseShapeError,
    as_int,
)

_SINGLE_EXPR = re.compile(r"^\{\{\s*([A-Za-z_][\w.]*)\s*\}\}$")
_ENV = Environment(undefined=StrictUndefined, autoescape=False)

DEFAULT_BODY = {"model": "{{ model }}", "prompt": "{{ prompt }}", "system": "{{ system }}"}


def _lookup(context: dict[str, Any], dotted: str) -> Any:
    value: Any = context
    for part in dotted.split("."):
        value = value[part] if isinstance(value, dict) else getattr(value, part)
    return value


def render_template(obj: Any, context: dict[str, Any]) -> Any:
    if isinstance(obj, dict):
        return {k: render_template(v, context) for k, v in obj.items()}
    if isinstance(obj, list):
        return [render_template(v, context) for v in obj]
    if isinstance(obj, str):
        single = _SINGLE_EXPR.match(obj)
        if single:
            try:
                return _lookup(context, single.group(1))
            except (KeyError, AttributeError):
                pass
        return _ENV.from_string(obj).render(**context)
    return obj


class GenericAdapter(BaseAdapter):
    def __init__(self, model: ModelConfig):
        super().__init__(model)
        assert model.generic is not None
        self.cfg = model.generic
        r = self.cfg.response
        self._text = jsonpath_parse(r.text)
        self._tin = jsonpath_parse(r.tokens_in) if r.tokens_in else None
        self._tout = jsonpath_parse(r.tokens_out) if r.tokens_out else None

    def build_request(
        self, endpoint: EndpointConfig, prompt: ChatPrompt, params: dict[str, Any]
    ) -> RequestSpec:
        context = {
            "prompt": prompt.user,
            "system": prompt.system or "",
            "model": self.model.model,
            "params": params,
        }
        template = self.cfg.request.body if self.cfg.request.body is not None else DEFAULT_BODY
        body = render_template(template, context)
        url = endpoint.url.rstrip("/") + self.cfg.request.path
        return RequestSpec(self.cfg.request.method, url, body)

    @staticmethod
    def _first(expr: Any, body: Any) -> Any:
        matches = expr.find(body)
        return matches[0].value if matches else None

    def parse_response(self, body: Any) -> Completion:
        text = self._first(self._text, body)
        if text is None:
            raise ResponseShapeError(f"response path {self.cfg.response.text} matched nothing")
        return Completion(
            text=text if isinstance(text, str) else str(text),
            tokens_in=as_int(self._first(self._tin, body)) if self._tin else 0,
            tokens_out=as_int(self._first(self._tout, body)) if self._tout else 0,
            raw=body,
        )
