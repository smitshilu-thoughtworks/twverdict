"""Work items: one model call for one (record, judge) pair.

A judge is one (model, repeat index) pair. Repeats get their own temperature
and/or seed from the panel config, and the repeat index is always part of the
cache key, so repeats never collapse onto one cached response.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from twverdict.config.schema import ModelConfig, PanelMember, TargetConfig
from twverdict.providers.adapters import ChatPrompt
from twverdict.storage.cache import cache_key

EVAL_JUDGE_ID = "target"


@dataclass(frozen=True)
class JudgeSpec:
    id: str
    model: str
    repeat: int
    params: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)


@dataclass(frozen=True)
class WorkItem:
    record_id: str
    judge: JudgeSpec
    prompt: ChatPrompt
    cache_key: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.record_id, self.judge.id)


def expand_panel(panel: list[PanelMember], models: dict[str, ModelConfig]) -> list[JudgeSpec]:
    judges: list[JudgeSpec] = []
    used: set[str] = set()
    for member in panel:
        base = {**models[member.model].params, **member.params}
        for i in range(member.repeats):
            params = dict(base)
            if member.temperatures:
                params["temperature"] = member.temperatures[i % len(member.temperatures)]
            if member.seeds == "auto":
                params["seed"] = member.base_seed + i
            elif member.seeds:
                params["seed"] = member.seeds[i % len(member.seeds)]
            judge_id = f"{member.model}#{i}"
            n = 1
            while judge_id in used:
                n += 1
                judge_id = f"{member.model}.{n}#{i}"
            used.add(judge_id)
            judges.append(JudgeSpec(judge_id, member.model, i, params))
    return judges


def target_judge(target: TargetConfig, models: dict[str, ModelConfig]) -> JudgeSpec:
    params = {**models[target.model].params, **target.params}
    return JudgeSpec(EVAL_JUDGE_ID, target.model, 0, params)


def model_identity(model: ModelConfig) -> str:
    """Everything about a model that changes its output (not endpoints, keys or prices)."""
    data = {
        "provider": model.provider,
        "model": model.model,
        "generic": model.generic.model_dump(mode="json") if model.generic else None,
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def make_item(
    record_id: str,
    judge: JudgeSpec,
    prompt: ChatPrompt,
    model: ModelConfig,
    template_hash: str,
) -> WorkItem:
    rendered = hashlib.sha256(
        json.dumps({"system": prompt.system, "user": prompt.user}).encode()
    ).hexdigest()
    key = cache_key(
        template=template_hash,
        input=rendered,
        model=model_identity(model),
        params=judge.params,
        repeat=judge.repeat,
    )
    return WorkItem(record_id, judge, prompt, key)
