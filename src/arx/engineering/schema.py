"""JSON Schema contract for report interchange. Mirrors the standalone reader."""

from .catalog import IDS, STATES
from .engine import SCHEMA
from .reports import DICTS, LISTS


def contract():
    obj = {"type": "object"}
    array = {"type": "array"}
    nullable = {"type": ["string", "null"]}
    provider_fields = {k: {"enum": v.split()} for k, v in STATES.items()}
    provider_fields.update(
        id={"enum": IDS + ["android-sdk"]},
        path=nullable,
        version=nullable,
        architecture=nullable,
        locations={"type": "array", "items": obj},
        evidence={"type": "array", "items": obj},
    )
    provider = {
        "type": "object",
        "properties": provider_fields,
        "required": list(provider_fields),
    }
    fields = {k: obj for k in sorted(DICTS)}
    fields.update({k: array for k in sorted(LISTS)})
    fields.update(
        schema_version={"const": SCHEMA},
        scanner={
            "type": "object",
            "required": ["name", "version"],
            "properties": {"name": {"const": "ARX"}, "version": {"type": "string"}},
        },
        generated_at={"type": ["string", "null"], "format": "date-time"},
        observation=obj,
        project={"type": ["object", "null"]},
        historical_comparison={"type": ["object", "null"]},
        providers={
            "type": "object",
            "propertyNames": {"enum": IDS + ["android-sdk"]},
            "additionalProperties": provider,
        },
    )
    for k in (
        "python_environments",
        "compatibility",
        "contradictions",
        "production_preflight",
        "evidence",
    ):
        fields[k] = {"type": "array", "items": obj}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "ARX engineering observation 5.0",
        "type": "object",
        "required": sorted(fields),
        "properties": fields,
    }
