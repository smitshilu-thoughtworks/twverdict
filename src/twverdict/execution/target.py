"""Targets and prompt rendering.

A target is "something that turns a record into a response". v1 ships the LLM
target: render the prompt template for the record and call a configured model.
Because models include the ``generic`` provider, the same target can call your
own service (request body template + JSONPath extraction) with no engine change.

Template variables: ``input`` (the record's input text), ``record`` (all fields),
``labels`` (list) and ``labels_text`` (comma-separated).
"""

from __future__ import annotations

from jinja2 import Environment, StrictUndefined, TemplateError, UndefinedError

from twverdict.config.loader import PromptText
from twverdict.providers.adapters import ChatPrompt
from twverdict.storage.datasets import Record


class PromptRenderError(ValueError):
    pass


class PromptRenderer:
    def __init__(self, prompt: PromptText, labels: list[str]):
        env = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False)
        try:
            self._user = env.from_string(prompt.template)
            self._system = env.from_string(prompt.system) if prompt.system else None
        except TemplateError as exc:
            raise PromptRenderError(f"prompt template is invalid: {exc}") from exc
        self.labels = labels

    def render(self, record: Record) -> ChatPrompt:
        context = {
            "input": record.input_text,
            "record": record.fields,
            "labels": self.labels,
            "labels_text": ", ".join(self.labels),
        }
        try:
            user = self._user.render(**context)
            system = self._system.render(**context) if self._system else None
        except UndefinedError as exc:
            raise PromptRenderError(f"record '{record.id}': {exc.message}") from exc
        return ChatPrompt(user=user.strip(), system=system.strip() if system else None)
