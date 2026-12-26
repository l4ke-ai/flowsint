import pytest

from flowsint_enrichers.whois_privacy import is_hidden


@pytest.mark.parametrize(
    "value",
    [
        "REDACTED FOR PRIVACY",
        "Redacted for Privacy Purposes",
        "DATA REDACTED",
        "redacted",
        "Data Protected",
        "Not Disclosed",
        "Statutory Masking Enabled",
        "GDPR Masked",
        "Statutory Masking / Anonymised",
        "Private Person",
        "Registration Private",
        "Domains By Proxy, LLC",
        "Withheld for Privacy ehf",
        "Whois Privacy Protection Service, Inc.",
        "Contact Privacy Inc. Customer 0123456789",
        "Privacy Protect, LLC (PrivacyProtect.org)",
        "Super Privacy Service LTD c/o Dynadot",
        "example.com@domainsbyproxy.com",
    ],
)
def test_placeholder_is_hidden(value):
    assert is_hidden(value)


@pytest.mark.parametrize(
    "value",
    [
        "Privacy International",
        "Electronic Privacy Information Center",
        "Institute for Privacy Research",
        "Data Protection Commission",
        "Proxy Films LLC",
        "Anonymous Content",
        "Private Person Films",
        "Jeanne Exemple",
        "privacy@example.com",
        "+1.2025550123",
        "",
        None,
    ],
)
def test_real_owner_is_not_hidden(value):
    assert not is_hidden(value)
