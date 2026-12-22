# SPDX-License-Identifier: Apache-2.0
"""The look of the console, as data (S39-03, ADR 0064; its vocabulary is the graal design system's, ADR 0299).

The community edition serves ONE theme: its default. A plugin may provide another through
`extensions.declare_theme_provider`; whatever it provides is validated here, then served. An invalid theme
is never served: the route answers the default theme instead, so a theme can never break the console.

This module is the Python half of `@graalsystems/theme`. It is driven by the files `graal-theme data` writes
(`theme_data/`, copied by `apps/web/scripts/export-theme-defaults.mts`): the two JSON Schemas, the budget,
the roles with their legacy names, the defaults, the derivation formulas and the shipped themes. A theme is
judged in this order, which is the design system's:

1. the former `--tranibor-*` role names are refused since 0.35.0 (`normalise_legacy` still renames them,
   for the design system's conformance suite, and the API turns its warnings into errors);
2. a source theme (`extends`) is flattened onto its shipped parent (`resolve`);
3. the resolved-form JSON Schema (`jsonschema`, Draft 2020-12);
4. the product's own constraint: files live under `/api/v1/`;
5. the contrast budget of `budget.json`, on the EFFECTIVE colours (defaults, overrides, re-derived roles).

`tests/test_theme_conformance.py` runs the design system's conformance cases: the same case gives the
same violation ids (and the same theme) here as in JavaScript. `validate_theme` is public so that a plugin
can run the same check when its operator WRITES a theme.
"""

from __future__ import annotations

import copy
import inspect
import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, TypeGuard

import structlog
from jsonschema import Draft202012Validator, ValidationError, validators
from pydantic import BaseModel, ConfigDict, Field

from . import theme_color as colour
from .extensions import theme_provider

logger = structlog.get_logger(__name__)

Mode = Literal["dark", "light"]
MODES: tuple[Mode, ...] = ("dark", "light")

#: The console's files are served by this API: a theme may reference nothing else.
ASSET_PREFIX = "/api/v1/"
SCHEMA_VERSION = 1
MAX_EXTENDS_DEPTH = 4

THEME_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
ORG_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")

_DATA = Path(__file__).with_name("theme_data")
_MISSING: Any = object()


def _read(name: str) -> Any:
    return json.loads((_DATA / name).read_text("utf-8"))


# ───────────────────────────── the data of the design system ─────────────────────────────


@lru_cache(maxsize=1)
def load_defaults() -> dict[str, Any]:
    """`{schema_version, dark, light}`: the 101 overridable roles as `#rrggbb`, derived ones evaluated."""
    data: dict[str, Any] = _read("defaults.json")
    return data


@lru_cache(maxsize=1)
def _roles_file() -> dict[str, Any]:
    data: dict[str, Any] = _read("roles.json")
    return data


@lru_cache(maxsize=1)
def themable_roles() -> tuple[str, ...]:
    """The roles a theme may override, in the design system's order."""
    return tuple(r["name"] for r in _roles_file()["roles"] if r["overridable"])


@lru_cache(maxsize=1)
def legacy_roles() -> dict[str, str]:
    """`{legacy --tranibor-* name: graal role}` (`roles.json`, `legacy.tranibor`)."""
    table: dict[str, str] = _roles_file()["legacy"]["tranibor"]
    return table


#: The former `--tranibor-*` names, to recognise a theme written in them. Private since 0.35.0: the enterprise
#: edition keeps its own copy (tranibor_ee.anciens_noms) for the layers it stored under those names.
_LEGACY_ROLES: dict[str, str] = legacy_roles()


@lru_cache(maxsize=2)
def _legacy_priority(vocabulary: str) -> dict[str, list[str]]:
    return {r["name"]: list(r["legacy"][vocabulary]) for r in _roles_file()["roles"]}


@lru_cache(maxsize=1)
def _derivations() -> dict[str, dict[str, dict[str, Any]]]:
    data: dict[str, dict[str, dict[str, Any]]] = _read("derivations.json")
    return data


@lru_cache(maxsize=1)
def _budget() -> dict[str, Any]:
    data: dict[str, Any] = _read("budget.json")
    return data


@lru_cache(maxsize=1)
def shipped_themes() -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = _read("shipped-themes.json")
    return data


@lru_cache(maxsize=1)
def _role_order() -> dict[str, int]:
    return {r["name"]: i for i, r in enumerate(_roles_file()["roles"])}


# ───────────────────────────── violations ─────────────────────────────


@dataclass(frozen=True)
class Violation:
    """One reason a theme is refused, or a warning: where, why, and the language-neutral `id`."""

    path: str
    message: str
    id: str = ""
    severity: Literal["error", "warning"] = "error"

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


def _strictly(violations: Iterable[Violation]) -> list[Violation]:
    return [Violation(v.path, v.message, v.id, "error") if v.severity == "warning" else v for v in violations]


def _to_path(segments: Iterable[str | int]) -> str:
    out = ""
    for segment in segments:
        if isinstance(segment, int):
            out += f"[{segment}]"
        else:
            out += segment if not out else f".{segment}"
    return out or "theme"


# ───────────────────────────── the schemas ─────────────────────────────


@lru_cache(maxsize=64)
def _regex(pattern: str) -> re.Pattern[str]:
    """A JSON Schema (ECMA-262) pattern in Python: ASCII classes; `$` is the end, not "before a newline"."""
    if pattern.endswith("$") and not pattern.endswith("\\$"):
        pattern = pattern[:-1] + r"\Z"
    return re.compile(pattern, re.ASCII)


def _pattern(validator: Any, pattern: str, instance: Any, schema: Any) -> Iterable[ValidationError]:
    if validator.is_type(instance, "string") and not _regex(pattern).search(instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


_Validator = validators.extend(  # type: ignore[no-untyped-call]
    Draft202012Validator, {"pattern": _pattern}
)


@lru_cache(maxsize=2)
def _schema_validator(form: str) -> Any:
    name = "theme.schema.json" if form == "source" else "theme.resolved.schema.json"
    return _Validator(_read(name))


def _schema_violations(theme: Any, form: str) -> list[Violation]:
    """Schema errors as violations: `schema.<keyword>`, `propertyNames` collapsed, one per place."""
    seen: dict[tuple[str, str], Violation] = {}
    for error in _schema_validator(form).iter_errors(theme):
        segments: list[str | int] = list(error.absolute_path)
        keyword = str(error.validator)
        if "propertyNames" in error.absolute_schema_path:
            keyword = "propertyNames"
            segments.append(str(error.instance))
        vid = f"schema.{keyword}"
        path = _to_path(segments)
        if (vid, path) not in seen:
            seen[(vid, path)] = Violation(path, error.message, vid)
    return list(seen.values())


@lru_cache(maxsize=1)
def _colour_pattern() -> re.Pattern[str]:
    return _regex(_read("theme.schema.json")["$defs"]["Colour"]["pattern"])


@lru_cache(maxsize=1)
def _source_asset_pattern() -> re.Pattern[str]:
    return _regex(_read("theme.schema.json")["$defs"]["Asset"]["pattern"])


def _is_object(value: Any) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict)


def _asset_paths(theme: Mapping[str, Any]) -> list[tuple[str, str]]:
    found = [(k, theme[k]) for k in ("logo", "logo_dark", "favicon") if isinstance(theme.get(k), str)]
    fonts = theme.get("fonts")
    if _is_object(fonts):
        for name, font in fonts.items():
            faces = font.get("faces") if _is_object(font) else None
            if isinstance(faces, list):
                for index, face in enumerate(faces):
                    if _is_object(face) and isinstance(face.get("src"), str):
                        found.append((f"fonts.{name}.faces[{index}].src", face["src"]))
    return found


# ───────────────────────────── the effective colours ─────────────────────────────


def _usable_overrides(value: Any) -> dict[str, str]:
    """The overrides that can be measured: an overridable role and a colour the schema accepts."""
    if not _is_object(value):
        return {}
    roles = set(themable_roles())
    return {
        role: colour_value
        for role, colour_value in value.items()
        if role in roles and isinstance(colour_value, str) and _colour_pattern().search(colour_value)
    }


def _operands(formula: Mapping[str, Any]) -> list[str]:
    items = [formula["ref"]] if "ref" in formula else list(formula["mix"])
    return [i for i in items if not i.startswith("#") and i != "transparent"]


def _dependent_roles(mode: Mode, overridden: set[str]) -> set[str]:
    """Roles that depend, through the formulas of `mode`, on an override (overridden ones excluded)."""
    formulas = _derivations()[mode]
    dirty: set[str] = set()
    changed = True
    while changed:
        changed = False
        for role, formula in formulas.items():
            if role in overridden or role in dirty:
                continue
            if any(o in overridden or o in dirty for o in _operands(formula)):
                dirty.add(role)
                changed = True
    return dirty


def _effective_hex(overrides: Mapping[str, str], mode: Mode) -> dict[str, str]:
    """`#rrggbb` of the overridable roles of `mode` under `overrides` (derived roles re-evaluated)."""
    dirty = _dependent_roles(mode, set(overrides))
    defaults = load_defaults()[mode]
    formulas = _derivations()[mode]
    roles = themable_roles()
    literals = {r: overrides.get(r, defaults[r]) for r in roles if r not in dirty}
    done: dict[str, colour.Oklch] = {}

    def operand(value: str) -> colour.Oklch:
        if value == "transparent":
            return colour.TRANSPARENT
        if value.startswith("#"):
            return colour.parse_color(value)
        return evaluate(value)

    def evaluate(name: str) -> colour.Oklch:
        if name in done:
            return done[name]
        if name in literals:
            value = colour.parse_color(literals[name])
        else:
            formula = formulas[name]
            if "ref" in formula:
                value = evaluate(formula["ref"])
            else:
                first, second = formula["mix"]
                value = colour.mix_oklab(operand(first), operand(second), formula["p"])
        done[name] = value
        return value

    out: dict[str, str] = {}
    for role in roles:
        literal = literals.get(role)
        if literal is None:
            out[role] = colour.to_hex_color(evaluate(role))
        elif literal.startswith("#"):
            out[role] = literal.lower()
        else:
            out[role] = colour.to_hex_color(colour.parse_color(literal))
    return out


def effective_tokens(theme: Mapping[str, Any], mode: Mode) -> dict[str, str]:
    """The 101 roles of a mode as `#rrggbb`: defaults, the theme's overrides, derived roles re-evaluated."""
    tokens = theme.get("tokens")
    return _effective_hex(_usable_overrides(tokens.get(mode) if _is_object(tokens) else None), mode)


def contrast_ratio(first: str, second: str) -> float:
    """WCAG contrast of two `#rrggbb`."""
    return colour.contrast_ratio(colour.hex_to_rgb(first), colour.hex_to_rgb(second))


def relative_luminance(value: str) -> float:
    return colour.relative_luminance(colour.hex_to_rgb(value))


# ───────────────────────────── the contrast budget ─────────────────────────────


def _expand(budget: Mapping[str, Any], value: Any) -> list[str]:
    items: list[str] = [] if value is None else list(value) if isinstance(value, list) else [value]
    out: list[str] = []
    for item in items:
        if item.startswith("@"):
            out.extend(budget["groups"][item[1:]])
        else:
            out.append(item)
    return out


def _gamut_violations(
    rule: Mapping[str, Any], raw: Any, overrides: Mapping[str, str], mode: Mode
) -> list[Violation]:
    """Every override written as `oklch(...)` must be inside the sRGB gamut."""
    out: list[Violation] = []
    for role, value in raw.items() if _is_object(raw) else []:
        if not (isinstance(value, str) and value.startswith("oklch(") and role in overrides):
            continue
        if not colour.is_in_srgb_gamut(colour.parse_color(value), rule["epsilon"]):
            out.append(
                Violation(
                    f"tokens.{mode}.{role}",
                    f"{role} ({value}) is outside the sRGB gamut",
                    f"budget.{rule['id']}",
                    _severity(rule),
                )
            )
    return out


def _cvd_failures(
    budget: Mapping[str, Any],
    rule: Mapping[str, Any],
    rgb: Callable[[Mapping[str, str], str], colour.Rgb],
    colours: Mapping[str, str],
    overrides: Mapping[str, str],
) -> list[tuple[str, float]]:
    """Chart series that a colour-blind person cannot tell apart; only when the theme sets a series."""
    series = _expand(budget, rule["roles"])
    if not any(role in overrides for role in series):
        return []
    failures: list[tuple[str, float]] = []
    for vision in rule["visions"]:
        for i, first in enumerate(series):
            for second in series[i + 1 :]:
                delta = colour.delta_e(rgb(colours, first), rgb(colours, second), vision)
                if delta < rule["min_delta_e"]:
                    text = (
                        f"{first} and {second} are {delta:.1f} apart ({vision}), "
                        f"at least {rule['min_delta_e']} is required"
                    )
                    failures.append((text, rule["min_delta_e"] - delta))
    return failures


def _mode_violations(theme: Mapping[str, Any], budget: Mapping[str, Any], mode: Mode) -> list[Violation]:
    raw = theme["tokens"].get(mode) if _is_object(theme.get("tokens")) else None
    overrides = _usable_overrides(raw)
    colours = _effective_hex(overrides, mode)
    over_cache: dict[str, dict[str, str]] = {}

    def over(base: str) -> dict[str, str]:
        if base not in over_cache:
            over_cache[base] = _effective_hex({**overrides, "background": colours[base]}, mode)
        return over_cache[base]

    def rgb(table: Mapping[str, str], role: str) -> colour.Rgb:
        if role not in table:
            raise KeyError(f"the budget names an unknown role: {role}")
        return colour.hex_to_rgb(table[role])

    out: list[Violation] = []

    def report(rule: Mapping[str, Any], failures: list[tuple[str, float]]) -> None:
        if not failures:
            return
        text = max(failures, key=lambda f: f[1])[0]
        more = f" ({len(failures)} failing pairs, the worst is shown)" if len(failures) > 1 else ""
        out.append(
            Violation(
                f"tokens.{mode}", f"{text} [{mode} mode]{more}", f"budget.{rule['id']}", _severity(rule)
            )
        )

    for rule in budget["rules"]:
        kind = rule["kind"]
        if kind == "contrast":
            report(rule, _contrast_failures(budget, rule, rgb, over, colours))
        elif kind == "luminance-order":
            darker = colour.relative_luminance(rgb(colours, rule["darker"]))
            than = colour.relative_luminance(rgb(colours, rule["than"]))
            if not darker < than:
                report(rule, [(f"{rule['darker']} is not darker than {rule['than']}", than - darker)])
        elif kind == "gamut":
            out.extend(_gamut_violations(rule, raw, overrides, mode))
        else:  # cvd
            report(rule, _cvd_failures(budget, rule, rgb, colours, overrides))
    return out


def _severity(rule: Mapping[str, Any]) -> Literal["error", "warning"]:
    return "warning" if rule.get("severity") == "warning" else "error"


def _contrast_failures(
    budget: Mapping[str, Any],
    rule: Mapping[str, Any],
    rgb: Callable[[Mapping[str, str], str], colour.Rgb],
    over: Callable[[str], dict[str, str]],
    colours: Mapping[str, str],
) -> list[tuple[str, float]]:
    failures: list[tuple[str, float]] = []
    hues: list[str | None] = list(_expand(budget, rule["hues"])) if "hues" in rule else [None]
    for hue in hues:

        def sub(name: str, hue: str | None = hue) -> str:
            return name if hue is None else name.replace("{hue}", hue)

        for fg in (sub(n) for n in _expand(budget, rule["fg"])):
            for bg in (sub(n) for n in _expand(budget, rule["bg"])):
                for base in rule.get("over") or [None]:
                    ratio = colour.contrast_ratio(
                        rgb(colours, fg), rgb(colours if base is None else over(base), bg)
                    )
                    on_base = "" if base is None else f" over {base}"
                    if "min" in rule and ratio < rule["min"]:
                        text = f"{fg} on {bg}{on_base} is {ratio:.2f}:1, at least {rule['min']}:1 is required"
                        failures.append((text, rule["min"] - ratio))
                    elif "max" in rule and ratio > rule["max"]:
                        text = f"{fg} on {bg}{on_base} is {ratio:.2f}:1, at most {rule['max']}:1 is required"
                        failures.append((text, ratio - rule["max"]))
    return failures


def evaluate_budget(theme: Mapping[str, Any]) -> list[Violation]:
    """The budget's violations (`budget.<rule id>`) of a resolved theme, both modes."""
    budget = _budget()
    return [v for mode in MODES for v in _mode_violations(theme, budget, mode)]


# ───────────────────────────── legacy names ─────────────────────────────


def _speaks_legacy(theme: Mapping[str, Any]) -> bool:
    """True when a theme without `schema_version` holds a name that exists ONLY in the legacy table.

    `danger` and `info` are legacy names (text colours) and graal roles (solid colours): a document that
    holds nothing else is read as graal, so normalising twice never moves a colour (idempotence).
    """
    tokens = theme.get("tokens")
    if not _is_object(tokens):
        return False
    roles = set(themable_roles())
    return any(
        name in _LEGACY_ROLES and name not in roles
        for mode in MODES
        if _is_object(tokens.get(mode))
        for name in tokens[mode]
    )


def normalise_legacy(
    theme: Mapping[str, Any], source: Literal["auto", "tranibor", "lacydon", "none"] = "auto"
) -> tuple[dict[str, Any], list[Violation]]:
    """Rename the legacy `--tranibor-*` token names to graal roles and lower-case every colour.

    `accent`, `danger` and `info` mean different things in graal and in the legacy vocabulary: a theme that
    carries `schema_version` is already in graal names and is never renamed under `auto`.
    """
    violations: list[Violation] = []
    out: dict[str, Any] = copy.deepcopy(dict(theme))
    vocabulary = (
        source
        if source in ("tranibor", "lacydon")
        else "tranibor"
        if source == "auto" and "schema_version" not in theme and _speaks_legacy(theme)
        else None
    )
    legacy = vocabulary is not None
    names: Mapping[str, str] = _roles_file()["legacy"][vocabulary] if vocabulary else {}
    tokens = out.get("tokens")
    if not _is_object(tokens):
        return out, violations
    priority = _legacy_priority(vocabulary) if vocabulary else {}
    for mode in MODES:
        table = tokens.get(mode)
        if not _is_object(table):
            continue
        candidates: dict[str, list[tuple[str, Any, int]]] = {}
        for name, raw in table.items():
            renamed = names.get(name, name)
            rank = -1
            if renamed != name and legacy:
                order = priority.get(renamed, [])
                rank = order.index(name) if name in order else -1
            value = raw.lower() if isinstance(raw, str) else raw
            candidates.setdefault(renamed, []).append((name, value, rank))
            if renamed != name:
                violations.append(
                    Violation(
                        f"tokens.{mode}.{name}",
                        f'"{name}" is a legacy name, renamed to "{renamed}"',
                        "legacy.renamed",
                        "warning",
                    )
                )
        merged: dict[str, Any] = {}
        for target, items in candidates.items():
            winner = items[0]
            for item in items[1:]:
                if item[2] < winner[2]:
                    winner = item
            merged[target] = winner[1]
            if any(item[1] != winner[1] for item in items):
                listed = ", ".join(f'"{item[0]}"' for item in items)
                violations.append(
                    Violation(
                        f"tokens.{mode}.{target}",
                        f'{listed} all set "{target}" to different values; "{winner[0]}" wins',
                        "legacy.conflict",
                        "warning",
                    )
                )
        tokens[mode] = merged
    return out, violations


# ───────────────────────────── validate ─────────────────────────────


def validate(
    theme: Any,
    *,
    form: Literal["source", "resolved"] = "resolved",
    asset_prefix: str | None = ASSET_PREFIX,
    strict: bool = False,
    skip_budget: bool = False,
) -> list[Violation]:
    """Schema, then the product's file prefix, then the budget; warnings included (`strict`: all errors)."""
    violations = _schema_violations(theme, form)
    schema_errors = bool(violations)
    if _is_object(theme):
        if form == "source":
            if theme.get("extends", _MISSING) is None and theme.get("id") != "graal":
                violations.append(
                    Violation(
                        "extends", '"extends: null" is reserved to the graal theme', "extends.parent-null"
                    )
                )
            if isinstance(theme.get("extends"), str) and theme["extends"] == theme.get("id"):
                violations.append(Violation("extends", "a theme cannot extend itself", "extends.cycle"))
        elif asset_prefix is not None:
            for path, value in _asset_paths(theme):
                if not value.startswith(asset_prefix):
                    violations.append(
                        Violation(path, f'"{value}" does not start with "{asset_prefix}"', "asset.prefix")
                    )
    if form == "resolved" and not skip_budget and not schema_errors:
        violations.extend(evaluate_budget(theme))
    return _strictly(violations) if strict else violations


# ───────────────────────────── resolve ─────────────────────────────


def _non_empty(value: Any) -> bool:
    if value is None or value == "":
        return False
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return True


_DROPPED = {"extends", "schema_version", "$schema"}


def merge_themes(lower: Mapping[str, Any], higher: Mapping[str, Any]) -> dict[str, Any]:
    """`higher` over `lower`, field by field: scalars replace, radius and tokens merge by key, fonts whole."""
    out: dict[str, Any] = copy.deepcopy(dict(lower))
    for key, value in higher.items():
        if key in _DROPPED or not _non_empty(value):
            continue
        current = out.get(key)
        if key == "radius" and _is_object(value) and _is_object(current):
            for name, size in value.items():
                if _non_empty(size):
                    current[name] = size
        elif key == "fonts" and _is_object(value) and _is_object(current):
            for name, font in value.items():
                if _non_empty(font):
                    current[name] = copy.deepcopy(font)
        elif key == "tokens" and _is_object(value) and _is_object(current):
            for mode, table in value.items():
                if not _non_empty(table):
                    continue
                base = current.get(mode)
                if _is_object(table) and _is_object(base):
                    for role, colour_value in table.items():
                        if _non_empty(colour_value):
                            base[role] = colour_value
                else:
                    current[mode] = copy.deepcopy(table)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _flatten_node(
    node: Any,
    shipped: Mapping[str, Any],
    max_depth: int,
    keys: list[str],
    depth: int,
    violations: list[Violation],
) -> dict[str, Any]:
    if not _is_object(node):
        violations.append(Violation("theme", "a theme must be a JSON object", "schema.type"))
        return {}
    own, renamed = normalise_legacy(node)
    violations.extend(renamed)
    declared = own.get("extends", _MISSING)
    spec: Any = (None if own.get("id") == "graal" else "graal") if declared is _MISSING else declared
    parent: dict[str, Any] = {}
    if spec is None:
        if own.get("id") != "graal":
            violations.append(
                Violation("extends", '"extends: null" is reserved to the graal theme', "extends.parent-null")
            )
    elif not isinstance(spec, str):
        violations.append(
            Violation("extends", '"extends" must be a theme id or a relative path', "extends.unknown")
        )
    elif depth + 1 > max_depth:
        violations.append(
            Violation("extends", f"the extends chain is deeper than {max_depth}", "extends.depth")
        )
    elif spec not in shipped:
        # A relative path needs a file reader: the CLI has one, the API has none.
        violations.append(Violation("extends", f'"{spec}" is not a shipped theme', "extends.unknown"))
    elif f"shipped:{spec}" in keys or spec == own.get("id"):
        violations.append(Violation("extends", f'"{spec}" extends itself, directly or not', "extends.cycle"))
    else:
        parent = _flatten_node(
            shipped[spec], shipped, max_depth, [*keys, f"shipped:{spec}"], depth + 1, violations
        )
    return merge_themes(parent, own)


def _absolute(value: Any) -> Any:
    return f"/{value}" if isinstance(value, str) and _source_asset_pattern().search(value) else value


def resolve(
    layers: list[dict[str, Any]],
    *,
    shipped: Mapping[str, Any] | None = None,
    strict: bool = False,
    asset_prefix: str | None = ASSET_PREFIX,
    check: bool = True,
) -> tuple[dict[str, Any], list[Violation]]:
    """`resolve(layers)` of `@graalsystems/theme`: layers lowest to highest priority; `(theme, violations)`.

    Each layer is `{"theme": ..., "enabled"?: bool, "id"?: str}`. A bare file name becomes `/<name>`.
    """
    table = shipped if shipped is not None else shipped_themes()
    violations: list[Violation] = []
    enabled = [layer for layer in layers if layer.get("enabled") is not False]
    merged: dict[str, Any] = {}
    theme_id: str | None = None
    explicit_id: str | None = None
    if not enabled:
        merged = _flatten_node(
            table.get("graal", {"schema_version": 1, "id": "graal", "extends": None}),
            table,
            MAX_EXTENDS_DEPTH,
            [],
            0,
            violations,
        )
    for layer in enabled:
        flat = _flatten_node(layer.get("theme"), table, MAX_EXTENDS_DEPTH, [], 0, violations)
        merged = merge_themes(merged, flat)
        if isinstance(flat.get("id"), str):
            theme_id = flat["id"]
        if layer.get("id") is not None:
            explicit_id = layer["id"]
    final_id = explicit_id if explicit_id is not None else theme_id
    result: dict[str, Any] = {**merged, "schema_version": SCHEMA_VERSION}
    if final_id is not None:
        result["id"] = final_id
    result.setdefault("product_name", "graal")
    result.setdefault("default_mode", "dark")
    tokens = result.setdefault("tokens", {})
    if _is_object(tokens):
        tokens.setdefault("dark", {})
        tokens.setdefault("light", {})
    for key in ("logo", "logo_dark", "favicon"):
        if key in result:
            result[key] = _absolute(result[key])
    if _is_object(result.get("fonts")):
        for font in result["fonts"].values():
            for face in (
                font.get("faces", []) if _is_object(font) and isinstance(font.get("faces"), list) else []
            ):
                if _is_object(face) and "src" in face:
                    face["src"] = _absolute(face["src"])
    head = _strictly(violations) if strict else violations
    tail = validate(result, asset_prefix=asset_prefix, strict=strict) if check else []
    return result, [*head, *tail]


# ───────────────────────────── the served theme ─────────────────────────────


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ThemeFace(_Strict):
    src: str
    weight: int
    style: Literal["normal", "italic"]


class ThemeFont(_Strict):
    family: str
    weight: int
    faces: list[ThemeFace]


class ThemeRadius(_Strict):
    control: int | None = Field(default=None, ge=0, le=8)
    surface: int | None = Field(default=None, ge=0, le=12)
    #: Badges, chips, counters and bars (`rounded-pill`); dots and avatars stay round. None = round.
    pill: int | None = Field(default=None, ge=0, le=999)


class ThemeFonts(_Strict):
    title: ThemeFont | None = None
    sans: ThemeFont | None = None


class ThemeFooter(_Strict):
    text: str


class Theme(_Strict):
    """The shape of a served theme (the contract's `Theme`); the JSON Schemas are what judge it."""

    schema_version: Literal[1] | None = None
    id: str
    product_name: str
    default_mode: Mode
    tokens: dict[Mode, dict[str, str]]
    radius: ThemeRadius | None = None
    fonts: ThemeFonts | None = None
    logo: str | None = None
    logo_dark: str | None = None
    favicon: str | None = None
    footer: ThemeFooter | None = None


DEFAULT_THEME: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "id": "default",
    "product_name": "Tranibor",
    "default_mode": "dark",
    "tokens": {"dark": {}, "light": {}},
}


#: What a theme in the former names is told since 0.35.0 (ADR 0299 §6).
_FORMER_NAMES_REFUSED = "the former `--tranibor-*` role names are no longer read since 0.35.0 (ADR 0299 §6)"


def _former_names_refused(violations: Iterable[Violation]) -> list[Violation]:
    """`legacy.renamed` and `legacy.conflict` are errors for the API: it serves no theme in former names."""
    return [
        Violation(v.path, f"{v.message}: {_FORMER_NAMES_REFUSED}", v.id, "error")
        if v.id.startswith("legacy.")
        else v
        for v in violations
    ]


def check_theme(data: Any, *, strict: bool = False) -> list[Violation]:
    """Every finding about `data`, warnings included; a former role name is an error (`legacy.renamed`)."""
    if not isinstance(data, dict):
        return [Violation("theme", "must be an object", "schema.type")]
    if "extends" in data:
        return _former_names_refused(resolve([{"theme": data}], strict=strict)[1])
    renamed_theme, renamed = normalise_legacy(data)
    return [*_former_names_refused(renamed), *validate(renamed_theme, strict=strict)]


def validate_theme(data: Any) -> list[Violation]:
    """Every reason `data` is not a servable theme; empty = servable."""
    return [v for v in check_theme(data) if v.severity == "error"]


def normalise(data: dict[str, Any]) -> dict[str, Any]:
    """The theme as served: graal role names, lower-case colours, flattened, `schema_version` set."""
    if "extends" in data:
        theme = resolve([{"theme": data}], check=False)[0]
    else:
        theme, _ = normalise_legacy(data)
        theme["schema_version"] = SCHEMA_VERSION
    theme.pop("$schema", None)
    order = _role_order()
    for mode in MODES:
        table = theme["tokens"][mode]
        theme["tokens"][mode] = {k: table[k] for k in sorted(table, key=lambda r: (order.get(r, 10**6), r))}
    dumped: dict[str, Any] = Theme.model_validate(theme).model_dump(mode="json", exclude_none=True)
    return dumped


async def resolve_theme(session: Any, org: str | None) -> tuple[dict[str, Any], str]:
    """`(theme, source)`; `source` is `default`, `provided` or `fallback`. Never raises."""
    provider = theme_provider()
    if provider is None:
        return DEFAULT_THEME, "default"
    try:
        provided = provider(session, org)
        if inspect.isawaitable(provided):
            provided = await provided
    except Exception:
        logger.exception("theme.provider_failed", org=org)
        return DEFAULT_THEME, "fallback"
    if provided is None:
        return DEFAULT_THEME, "default"
    violations = validate_theme(provided)
    if violations:
        logger.error("theme.invalid", org=org, violations=[str(v) for v in violations])
        return DEFAULT_THEME, "fallback"
    return normalise(provided), "provided"
