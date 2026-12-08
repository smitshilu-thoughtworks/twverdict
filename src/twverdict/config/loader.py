"""Load a suite YAML file into a validated ``SuiteConfig``.

Responsibilities:
  * parse YAML while keeping line numbers (ruamel round-trip loader),
  * apply CLI overrides (CLI always wins over the file),
  * validate with pydantic and turn every error into a message that names the
    offending key path *and* the line in the file,
  * load prompt template files and compute the config hash.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import MarkedYAMLError

from twverdict.config.schema import NON_OUTPUT_KEYS, SuiteConfig
from twverdict.config.secrets import EnvResolver, SecretResolver, referenced_vars


class ConfigError(Exception):
    """Raised for any invalid configuration. ``str()`` is user-facing."""

    def __init__(self, problems: list[str], path: str | None = None):
        self.problems = problems
        self.path = path
        header = f"invalid config{f' in {path}' if path else ''}:"
        super().__init__("\n".join([header, *[f"  - {p}" for p in problems]]))


@dataclass
class PromptText:
    template: str
    system: str | None = None

    def as_text(self) -> str:
        if not self.system:
            return self.template.rstrip() + "\n"
        return f"# --- system ---\n{self.system.rstrip()}\n\n# --- user ---\n{self.template.rstrip()}\n"


@dataclass
class LoadedSuite:
    config: SuiteConfig
    path: Path | None
    base_dir: Path
    prompt: PromptText
    config_hash: str
    overrides: dict[str, Any] = field(default_factory=dict)

    def resolve_path(self, p: str) -> Path:
        candidate = Path(p).expanduser()
        return (candidate if candidate.is_absolute() else (self.base_dir / candidate)).resolve()

    @property
    def storage_root(self) -> Path:
        return self.resolve_path(self.config.storage.path)

    def snapshot_yaml(self) -> str:
        """The effective config as YAML. Secrets are still ``${VAR}`` placeholders."""
        data = self.config.model_dump(mode="json", exclude_none=True)
        buf = io.StringIO()
        yaml = YAML()
        yaml.default_flow_style = False
        yaml.dump(data, buf)
        return buf.getvalue()


# ------------------------------------------------------------------ YAML helpers


def _yaml() -> YAML:
    y = YAML(typ="rt")
    y.preserve_quotes = False
    return y


def _line_of(node: Any, loc: tuple[Any, ...]) -> int | None:
    """Best-effort: find the 1-based line for a pydantic error location."""
    line: int | None = None
    current = node
    for part in loc:
        if isinstance(current, CommentedMap) and part in current:
            try:
                line = current.lc.key(part)[0] + 1
            except (KeyError, TypeError, AttributeError):
                pass
            current = current[part]
        elif isinstance(current, CommentedSeq) and isinstance(part, int) and part < len(current):
            try:
                line = current.lc.item(part)[0] + 1
            except (KeyError, TypeError, AttributeError):
                pass
            current = current[part]
        # Otherwise the part is a union tag (e.g. 'bearer') or a missing key: skip it.
    if line is None and isinstance(node, CommentedMap):
        return None
    return line


def _loc_str(loc: tuple[Any, ...], root: Any) -> str:
    """Render a pydantic loc as models.gpt.endpoints[0].auth.token.

    Pydantic inserts union tags into locations (e.g. ``auth.bearer.token``). A
    string part that is not a key of the data at that point, and is not the final
    part (a missing required key), is such a tag and is dropped.
    """
    out = ""
    current = root
    for i, part in enumerate(loc):
        last = i == len(loc) - 1
        if isinstance(part, int):
            out += f"[{part}]"
            current = current[part] if isinstance(current, list) and part < len(current) else None
            continue
        in_data = isinstance(current, dict) and part in current
        looks_like_tag = "[" in str(part) or "'" in str(part)
        if not in_data and (not last or looks_like_tag):
            continue
        out += f".{part}" if out else str(part)
        current = current.get(part) if isinstance(current, dict) else None
    return out or "<root>"


def _set_path(root: CommentedMap, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    node: Any = root
    for part in parts[:-1]:
        if part not in node or not isinstance(node[part], dict):
            node[part] = CommentedMap()
        node = node[part]
    node[parts[-1]] = value


def parse_override(text: str) -> tuple[str, Any]:
    """Parse ``key.path=value`` where value is parsed as YAML (so 0.8, true, [a,b] work)."""
    if "=" not in text:
        raise ConfigError([f"--set expects KEY=VALUE, got '{text}'"])
    key, raw = text.split("=", 1)
    value = YAML(typ="safe").load(raw) if raw.strip() else ""
    return key.strip(), value


# --------------------------------------------------------------------- loading


def load_suite(
    path: str | Path | None = None,
    *,
    text: str | None = None,
    overrides: dict[str, Any] | None = None,
    resolver: SecretResolver | None = None,
    check_secrets: bool = True,
) -> LoadedSuite:
    """Load and validate a suite. Either ``path`` or ``text`` must be given."""
    overrides = dict(overrides or {})
    file_path = Path(path) if path else None
    label = str(file_path) if file_path else "<string>"

    if text is None:
        if file_path is None:
            raise ConfigError(["no config given"])
        if not file_path.exists():
            raise ConfigError([f"config file not found: {file_path}"])
        text = file_path.read_text(encoding="utf-8")

    try:
        raw = _yaml().load(text)
    except MarkedYAMLError as exc:
        mark = exc.problem_mark
        where = f"line {mark.line + 1}, column {mark.column + 1}" if mark else "unknown position"
        raise ConfigError([f"YAML syntax error at {where}: {exc.problem}"], label) from exc

    if raw is None:
        raw = CommentedMap()
    if not isinstance(raw, CommentedMap):
        raise ConfigError(["top level of the config must be a mapping"], label)

    for key, value in overrides.items():
        _set_path(raw, key, value)

    plain = json.loads(json.dumps(raw, default=str))
    try:
        config = SuiteConfig.model_validate(plain)
    except ValidationError as exc:
        problems = []
        for err in exc.errors():
            loc = tuple(err["loc"])
            if err["type"] in ("union_tag_invalid", "union_tag_not_found"):
                loc = (*loc, "type")  # point at the discriminator key itself
            key = _loc_str(loc, plain)
            top = key.split(".")[0].split("[")[0]
            if any(key == k or key.startswith(k + ".") for k in overrides) or top in overrides:
                where = "(from command line)"
            else:
                line = _line_of(raw, loc)
                where = f"line {line}" if line else "(missing)"
            msg = err["msg"].removeprefix("Value error, ")
            problems.append(f"{key} {where}: {msg}")
        raise ConfigError(problems, label) from None

    base_dir = file_path.parent.resolve() if file_path else Path.cwd()
    prompt = _load_prompt(config, base_dir, label)
    if check_secrets:
        _check_secrets(config, resolver or EnvResolver(), label)

    return LoadedSuite(
        config=config,
        path=file_path,
        base_dir=base_dir,
        prompt=prompt,
        config_hash=config_hash(config, prompt),
        overrides=overrides,
    )


def _load_prompt(config: SuiteConfig, base_dir: Path, label: str) -> PromptText:
    def read(p: str, key: str) -> str:
        fp = Path(p) if Path(p).is_absolute() else base_dir / p
        if not fp.exists():
            raise ConfigError([f"{key}: file not found: {fp}"], label)
        return fp.read_text(encoding="utf-8")

    pc = config.prompt
    template = pc.template if pc.template else read(pc.template_file or "", "prompt.template_file")
    system = pc.system
    if pc.system_file:
        system = read(pc.system_file, "prompt.system_file")
    return PromptText(template=template, system=system)


def _check_secrets(config: SuiteConfig, resolver: SecretResolver, label: str) -> None:
    """Fail fast, naming the key, if a referenced env var is missing. Values are not kept."""
    problems = []

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{path}[{i}]")
        elif isinstance(obj, str):
            for name in referenced_vars(obj):
                if resolver.resolve(name) is None:
                    problems.append(f"{path}: environment variable ${{{name}}} is not set")

    models = config.model_dump(mode="json")["models"]
    walk(models, "models")
    if problems:
        raise ConfigError(problems, label)


def config_hash(config: SuiteConfig, prompt: PromptText) -> str:
    data = config.model_dump(mode="json", exclude=NON_OUTPUT_KEYS)
    data["_prompt"] = {"template": prompt.template, "system": prompt.system}
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
