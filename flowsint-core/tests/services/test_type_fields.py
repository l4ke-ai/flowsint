"""Which fields the interface shows as lists."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from flowsint_core.core.services.type_registry_service import TypeRegistryService
from flowsint_types import TYPE_REGISTRY


@pytest.fixture
def fields():
    service = TypeRegistryService(db=MagicMock(), custom_type_repo=MagicMock())

    def of(name):
        described = service.get_type(uuid4(), name)
        return {field["name"]: field for field in described["fields"]}

    return of


@pytest.mark.parametrize(
    "type_name, field, kind",
    [
        ("Individual", "aliases", "list"),
        ("Individual", "email_addresses", "list"),
        ("Individual", "phone_numbers", "list"),
        ("Individual", "ip_addresses", "list"),
        ("ASN", "cidrs", "list"),
        # One text is not enough for these
        ("Individual", "previous_addresses", "text"),
        ("Individual", "current_address", "text"),
        ("Organization", "dirigeants", "text"),
        ("Leak", "leak", "text"),
    ],
)
def test_kind_of_field(fields, type_name, field, kind):
    assert fields(type_name)[field]["type"] == kind


def test_networks_of_asn_are_not_required(fields):
    asn = fields("ASN")

    assert (asn["asn_str"]["required"], asn["cidrs"]["required"]) == (True, False)


def test_every_list_accepts_text(fields):
    """A list in the interface sends texts, a type must not fail on them."""
    for name in ("Individual", "ASN"):
        model = TYPE_REGISTRY.get(name)
        lists = [f for f, data in fields(name).items() if data["type"] == "list"]
        assert lists
        model(**{"asn_str": "AS1", "full_name": "A", **{f: ["x"] for f in lists}})
