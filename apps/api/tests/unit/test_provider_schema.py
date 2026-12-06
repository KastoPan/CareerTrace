from app.providers.openai_compatible import _strict_json_schema
from app.schemas.agents import ReviewResult


def test_strict_schema_requires_all_object_properties() -> None:
    schema = _strict_json_schema(ReviewResult)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    for definition in schema.get("$defs", {}).values():
        if definition.get("type") == "object":
            assert definition["additionalProperties"] is False
            assert set(definition["required"]) == set(definition["properties"])
