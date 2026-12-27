"""Lists of entities typed by a user, who can only enter text."""

import pytest

from flowsint_types import ASN, Individual


def individual(**fields):
    return Individual(full_name="A", **fields)


def asn(**fields):
    return ASN(asn_str="AS64496", **fields)


CASES = [
    (individual, "email_addresses", "a@example.com", "b@example.com"),
    (individual, "phone_numbers", "+12025550123", "+12025550124"),
    (individual, "ip_addresses", "192.0.2.1", "192.0.2.2"),
    (asn, "cidrs", "192.0.2.0/24", "198.51.100.0/24"),
]


@pytest.mark.parametrize("make, field, first, second", CASES)
def test_texts_become_entities(make, field, first, second):
    def labels(value):
        return [item.nodeLabel for item in getattr(make(**{field: value}), field)]

    assert labels([first, second]) == [first, second]
    assert labels(first) == [first]  # not a list of its letters
    assert labels([first, "wrong"]) == [first]
    [entity] = getattr(make(**{field: [first]}), field)
    assert labels([entity, entity.model_dump(mode="json")]) == [first, first]


def test_network_with_host_bits():
    assert str(asn(cidrs=["192.0.2.7/24"]).cidrs[0].network) == "192.0.2.0/24"


def test_addresses():
    def labels(value):
        person = individual(previous_addresses=value)
        return [place.nodeLabel for place in person.previous_addresses]

    assert labels("Выдуманная ул., 1") == ["Выдуманная ул., 1"]
    assert labels(["Выдуманная ул., 1", " ", {"address": "2", "city": "Город"}]) == [
        "Выдуманная ул., 1",
        "2, Город",
    ]
