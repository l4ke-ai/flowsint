import pytest

from app.api.schemas.enricher_template import (
    EnricherTemplateCreate,
    EnricherTemplateUpdate,
)


def content(**output):
    return {
        "name": "t",
        "category": "Ip",
        "version": 1.0,
        "input": {"type": "Ip"},
        "request": {"method": "GET", "url": "https://example.com"},
        "response": {"expect": "json"},
        "output": {"type": "Ip", **output},
    }


SAVES = [
    lambda data: EnricherTemplateCreate(name="t", category="Ip", content=data),
    lambda data: EnricherTemplateUpdate(content=data),
]


@pytest.mark.parametrize("save", SAVES)
def test_wrong_relationship_is_not_saved(save):
    for name in ("resolves to", "", "A\n", 5):
        with pytest.raises(ValueError, match="output.relationship"):
            save(content(relationship=name))


@pytest.mark.parametrize("save", SAVES)
def test_relationship_is_optional(save):
    for output in ({}, {"relationship": None}, {"relationship": "RESOLVES_TO"}):
        assert save(content(**output)).content == content(**output)
