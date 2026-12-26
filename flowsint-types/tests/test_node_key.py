import pytest

from flowsint_types import (
    ASN,
    Device,
    Domain,
    File,
    Individual,
    Message,
    Organization,
    Port,
    SocialAccount,
    Website,
    Whois,
)


@pytest.mark.parametrize(
    "first, second",
    [
        (ASN(asn_str="AS1"), ASN(asn_str="AS1", name="Example")),
        (Website(url="https://example.com"), Website(url="https://example.com/")),
        (Organization(name="Old", siren="1"), Organization(name="New", siren="1")),
        (
            File(filename="a", hash_sha256="0" * 64),
            File(filename="b", hash_sha256="0" * 64),
        ),
        (Whois(domain="example.com"), Whois(domain="example.com", registrar="X")),
    ],
    ids=lambda entity: type(entity).__name__,
)
def test_one_entity_has_one_key(first, second):
    assert first.compute_key() == second.compute_key()


@pytest.mark.parametrize(
    "first, second",
    [
        (Message(message_id="1", content="+1"), Message(message_id="2", content="+1")),
        (
            Message(message_id="1", content="+1", platform="a"),
            Message(message_id="1", content="+1", platform="b"),
        ),
        (Organization(name="X", siren="1"), Organization(name="X", siren="2")),
        (
            Individual(full_name="Ann Lee", birth_date="1980"),
            Individual(full_name="Ann Lee", birth_date="1990"),
        ),
        (
            Device(device_id="Not Found", last_seen="2024-01-01"),
            Device(device_id="Not Found", last_seen="2024-01-02"),
        ),
        (File(filename="scan.pdf", path="/a"), File(filename="scan.pdf", path="/b")),
    ],
    ids=lambda entity: type(entity).__name__,
)
def test_same_label_of_two_entities_is_two_keys(first, second):
    assert first.nodeLabel == second.nodeLabel
    assert first.compute_key() != second.compute_key()


@pytest.mark.parametrize("entity", [Individual(full_name="Ann Lee"), Port(number=443)])
def test_data_that_does_not_identify_gives_no_key(entity):
    assert entity.compute_key() is None


def test_same_user_name_on_two_sites_is_two_accounts():
    first, second = (
        SocialAccount(username="ann", profile_url=f"https://{site}/ann")
        for site in ("a.example", "b.example")
    )
    assert first.compute_key() != second.compute_key()


def test_key_does_not_depend_on_the_label():
    domain = Domain(domain="example.com")
    domain.nodeLabel = "my label"
    assert domain.compute_key() == "example.com"
