"""The OpenAPI document must be strongly typed, because Track 2 generates its client from it.

A schema node that says nothing about its type becomes ``any`` or ``unknown`` in generated
TypeScript. The walk below fails on every such node and names where it is. ``app.openapi()``
only needs the route table, so no database or upstream is involved (the lifespan never runs).
"""

from typing import Any

import pytest

from app.main import create_app
from tests.conftest import make_settings

# A node must say what it is with one of these (a ``$ref`` is checked at its target).
TYPING_KEYS = ("type", "$ref", "anyOf", "oneOf", "allOf", "enum")
SCHEMA_LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")
SCHEMA_REF_PREFIX = "#/components/schemas/"


def schema_problems(node: Any, path: str) -> list[str]:
    """Every weak-type problem in one schema node and everything nested under it."""
    if not isinstance(node, dict):
        return [f"{path}: schema is {node!r}, not an object"]
    if not any(key in node for key in TYPING_KEYS):
        return [f"{path}: no type, $ref, anyOf, oneOf, allOf or enum"]

    problems: list[str] = []
    extra = node.get("additionalProperties")
    if extra is True:
        problems.append(f"{path}: additionalProperties is true")
    elif isinstance(extra, dict):
        problems.extend(schema_problems(extra, f"{path}.additionalProperties"))

    if node.get("type") == "array":
        if "items" not in node:
            problems.append(f"{path}: array without items")
        else:
            problems.extend(schema_problems(node["items"], f"{path}.items"))
    elif "items" in node:
        problems.extend(schema_problems(node["items"], f"{path}.items"))

    if node.get("type") == "object" and "properties" not in node and extra is None:
        problems.append(f"{path}: object with neither properties nor additionalProperties")

    for name, child in node.get("properties", {}).items():
        problems.extend(schema_problems(child, f"{path}.properties.{name}"))
    for key in SCHEMA_LISTS:
        for index, child in enumerate(node.get(key, [])):
            problems.extend(schema_problems(child, f"{path}.{key}[{index}]"))
    return problems


def _content_schemas(content: dict[str, Any], path: str) -> dict[str, Any]:
    return {
        f"{path}.content[{media_type}]": body["schema"]
        for media_type, body in content.items()
        if "schema" in body
    }


def document_schemas(document: dict[str, Any]) -> dict[str, Any]:
    """Every schema in the document, keyed by where it sits."""
    schemas: dict[str, Any] = {
        f"components.schemas.{name}": schema
        for name, schema in document.get("components", {}).get("schemas", {}).items()
    }
    for route, operations in document["paths"].items():
        for method, operation in operations.items():
            where = f"paths.{route}.{method}"
            for parameter in operation.get("parameters", []):
                if "schema" in parameter:
                    schemas[f"{where}.parameters[{parameter['name']}]"] = parameter["schema"]
            schemas.update(
                _content_schemas(operation.get("requestBody", {}).get("content", {}), where)
            )
            for status, response in operation.get("responses", {}).items():
                schemas.update(
                    _content_schemas(response.get("content", {}), f"{where}.responses[{status}]")
                )
    return schemas


def dangling_refs(document: dict[str, Any]) -> list[str]:
    """``$ref`` targets that name a component the document does not define."""
    defined = set(document.get("components", {}).get("schemas", {}))
    missing: list[str] = []

    def visit(node: Any, path: str) -> None:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and (
                not ref.startswith(SCHEMA_REF_PREFIX)
                or ref.removeprefix(SCHEMA_REF_PREFIX) not in defined
            ):
                missing.append(f"{path}: {ref}")
            for key, child in node.items():
                visit(child, f"{path}.{key}")
        elif isinstance(node, list):
            for index, child in enumerate(node):
                visit(child, f"{path}[{index}]")

    visit(document, "$")
    return missing


@pytest.fixture(scope="module")
def openapi_document() -> dict[str, Any]:
    document: dict[str, Any] = create_app(make_settings()).openapi()
    return document


def test_openapi_document_covers_every_endpoint(openapi_document: dict[str, Any]) -> None:
    # Guards the walk below: a document with no routes would pass it vacuously.
    assert {
        "/health",
        "/ready",
        "/properties/{bbl}",
        "/properties/{bbl}/violation-records",
        "/properties/{bbl}/corrective-actions",
        "/properties/{bbl}/corrective-actions/review",
        "/properties/{bbl}/corrective-actions/runs",
        "/properties/{bbl}/corrective-actions/reports/{report_id}/review",
        "/search",
    } <= set(openapi_document["paths"])
    assert {
        "PropertyProfile",
        "ViolationRecords",
        "CorrectiveActionsPublic",
        "CorrectiveActionsReviewer",
    } <= set(openapi_document["components"]["schemas"])


def test_openapi_schemas_are_all_typed(openapi_document: dict[str, Any]) -> None:
    problems = [
        problem
        for where, schema in document_schemas(openapi_document).items()
        for problem in schema_problems(schema, where)
    ]

    assert problems == []


def test_openapi_refs_all_resolve(openapi_document: dict[str, Any]) -> None:
    assert dangling_refs(openapi_document) == []


@pytest.mark.parametrize(
    ("node", "expected"),
    [
        ({"title": "Input"}, "no type"),
        ({"type": "object", "additionalProperties": True}, "additionalProperties is true"),
        ({"type": "array"}, "array without items"),
        ({"type": "array", "items": {}}, "no type"),
        ({"type": "object"}, "neither properties nor additionalProperties"),
        (
            {"type": "object", "properties": {"x": {"description": "untyped"}}},
            "properties.x: no type",
        ),
        ({"anyOf": [{"type": "string"}, {}]}, "anyOf[1]: no type"),
    ],
)
def test_schema_walk_flags_weak_nodes(node: dict[str, Any], expected: str) -> None:
    problems = schema_problems(node, "node")

    assert any(expected in problem for problem in problems)


@pytest.mark.parametrize(
    "node",
    [
        {"type": "string"},
        {"$ref": "#/components/schemas/Risk", "description": "sibling keywords are fine"},
        {"anyOf": [{"type": "string"}, {"type": "null"}]},
        {"enum": ["a", "b"]},
        {"type": "array", "items": {"type": "integer"}},
        {"type": "object", "properties": {"x": {"type": "string"}}},
        {"type": "object", "additionalProperties": {"type": "string"}},
    ],
)
def test_schema_walk_accepts_typed_nodes(node: dict[str, Any]) -> None:
    assert schema_problems(node, "node") == []
