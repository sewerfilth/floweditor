from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

VarType = str  # "int" | "float" | "bool" | "text" | "json" (kept as str for JSON-friendliness)


@dataclass(frozen=True)
class VarsSchema:
    """Project-level variable schema.

    - structures: grouped variable defaults, stored as {structure_name: {var_name: default_value}}
    - defaults: flattened dot-notation defaults {"structure.var": value}

    This is intentionally minimal and JSON-friendly.
    """

    structures: dict[str, dict[str, Any]]
    defaults: dict[str, Any]
    locals_defaults_by_script: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Optional type info (soft typing). Keys match defaults.
    types: dict[str, VarType] = field(default_factory=dict)
    locals_types_by_script: dict[str, dict[str, VarType]] = field(default_factory=dict)


def _normalize_var_type(t: Any) -> VarType:
    s = str(t or "").strip().lower()
    if s in ("int", "integer"):
        return "int"
    if s in ("float", "double", "number"):
        return "float"
    if s in ("bool", "boolean"):
        return "bool"
    if s in ("text", "string", "str"):
        return "text"
    if s in ("json", "map", "dict", "object"):
        return "json"
    return "text"


def _infer_var_type(v: Any) -> VarType:
    if isinstance(v, bool):
        return "bool"
    # bool is a subclass of int; keep the bool check first.
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, (dict, list)):
        return "json"
    return "text"


def _coerce_value(v: Any, t: VarType) -> Any:
    tt = _normalize_var_type(t)
    if tt == "json":
        if v is None:
            return {}
        if isinstance(v, (dict, list)):
            return v
        if isinstance(v, str):
            s = v.strip()
            if (s.startswith("{") and s.endswith("}")) or (
                s.startswith("[") and s.endswith("]")
            ):
                try:
                    return json.loads(s)
                except Exception:
                    return {}
        return {}
    if tt == "text":
        if v is None:
            return ""
        return str(v)
    if tt == "bool":
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return bool(v)
        s = str(v or "").strip().lower()
        if s in ("true", "1", "yes", "y", "on"):
            return True
        if s in ("false", "0", "no", "n", "off", ""):
            return False
        return False
    if tt == "int":
        if isinstance(v, bool):
            return 1 if v else 0
        if isinstance(v, int):
            return v
        try:
            # Allow numeric strings and floats.
            return int(float(v))
        except Exception:
            return 0
    if tt == "float":
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        if isinstance(v, (int, float)):
            return float(v)
        try:
            return float(v)
        except Exception:
            return 0.0
    return str(v)


def _parse_typed_default(raw: Any) -> tuple[VarType, Any]:
    """Parse a stored default.

    Supported shapes:
    - legacy: primitive (bool/int/float/str/None)
    - typed: {"type": "int"|..., "value": ...}
    - typed (short): {"t": "int"|..., "v": ...}
    """

    if isinstance(raw, dict):
        t = _normalize_var_type(raw.get("type", raw.get("t")))
        if "value" in raw:
            v = raw.get("value")
        elif "v" in raw:
            v = raw.get("v")
        elif "default" in raw:
            v = raw.get("default")
        else:
            v = None
        return t, _coerce_value(v, t)

    t = _infer_var_type(raw)
    return t, _coerce_value(raw, t)


def _is_json_primitive(v: Any) -> bool:
    return v is None or isinstance(v, (bool, int, float, str))


def _is_typed_value(v: Any) -> bool:
    if not isinstance(v, dict):
        return False
    if "type" in v or "t" in v:
        return True
    return False


def normalize_defaults(data: Any) -> dict[str, Any]:
    """Normalize a flat {var_name: default} dict into JSON-friendly primitives."""

    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in data.items():
        if not isinstance(k, str) or not k.strip():
            continue
        if _is_json_primitive(v) or _is_typed_value(v):
            out[k.strip()] = v
        else:
            out[k.strip()] = str(v)
    return out


def normalize_locals_by_script(data: Any) -> dict[str, dict[str, Any]]:
    """Normalize per-script locals mapping.

    Expected shape:
      {"<script_id>": {"var": default, ...}, ...}
    """

    if not isinstance(data, dict):
        return {}

    out: dict[str, dict[str, Any]] = {}
    for sid, defaults in data.items():
        if not isinstance(sid, str) or not sid.strip():
            continue
        out[sid.strip()] = normalize_defaults(defaults)
    return out


def normalize_structures(data: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(data, dict):
        return {}

    out: dict[str, dict[str, Any]] = {}
    for struct_name, struct_vars in data.items():
        if not isinstance(struct_name, str) or not struct_name.strip():
            continue
        if not isinstance(struct_vars, dict):
            continue

        clean_vars: dict[str, Any] = {}
        for var_name, default in struct_vars.items():
            if not isinstance(var_name, str) or not var_name.strip():
                continue
            # Keep defaults JSON-friendly; unknown objects become strings.
            if _is_json_primitive(default) or _is_typed_value(default):
                clean_vars[var_name] = default
            else:
                clean_vars[var_name] = str(default)

        out[struct_name.strip()] = clean_vars

    return out


def flatten_structures(structures: dict[str, dict[str, Any]]) -> dict[str, Any]:
    defaults: dict[str, Any] = {}
    for struct_name, struct_vars in structures.items():
        for var_name, default in struct_vars.items():
            key = f"{struct_name}.{var_name}"
            defaults[key] = default
    return defaults


def merge_vars(*layers: dict[str, Any]) -> dict[str, Any]:
    """Merge variables left-to-right, with later layers overriding earlier."""
    out: dict[str, Any] = {}
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        for k, v in layer.items():
            if not isinstance(k, str) or not k.strip():
                continue
            out[k] = v
    return out


def schema_from_project_settings(project_settings: dict[str, Any]) -> VarsSchema:
    """Extract variable schema from project settings.

    Stored under:
    - project_settings["structures"]: structure defaults
    - project_settings["vars_defaults"]: optional flat defaults (overrides structure-derived defaults)
    """

    structures = normalize_structures(project_settings.get("structures"))
    derived_raw = flatten_structures(structures)

    derived: dict[str, Any] = {}
    types: dict[str, VarType] = {}
    for k, raw in (derived_raw or {}).items():
        t, v = _parse_typed_default(raw)
        derived[k] = v
        types[k] = t

    flat = project_settings.get("vars_defaults")
    flat_defaults_raw = flat if isinstance(flat, dict) else {}
    flat_defaults_raw = normalize_defaults(flat_defaults_raw)
    flat_defaults: dict[str, Any] = {}
    for k, raw in flat_defaults_raw.items():
        t, v = _parse_typed_default(raw)
        flat_defaults[k] = v
        types[k] = t  # overrides derived

    defaults = merge_vars(derived, flat_defaults)

    locals_defaults_by_script_raw = normalize_locals_by_script(
        project_settings.get("locals_defaults")
    )
    locals_defaults_by_script: dict[str, dict[str, Any]] = {}
    locals_types_by_script: dict[str, dict[str, VarType]] = {}
    for sid, defaults_raw in (locals_defaults_by_script_raw or {}).items():
        if not isinstance(sid, str) or not isinstance(defaults_raw, dict):
            continue
        d_out: dict[str, Any] = {}
        t_out: dict[str, VarType] = {}
        for k, raw in defaults_raw.items():
            tt, vv = _parse_typed_default(raw)
            d_out[k] = vv
            t_out[k] = tt
        locals_defaults_by_script[sid] = d_out
        locals_types_by_script[sid] = t_out

    return VarsSchema(
        structures=structures,
        defaults=defaults,
        locals_defaults_by_script=locals_defaults_by_script,
        types=types,
        locals_types_by_script=locals_types_by_script,
    )
