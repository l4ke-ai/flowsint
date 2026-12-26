"""Every registered enricher needs tests/enrichers/test_<enricher name>.py."""

import re
from pathlib import Path

import flowsint_enrichers
from flowsint_enrichers import ENRICHER_REGISTRY

HERE = Path(__file__).parent

# Enrichers still without behaviour tests: https://github.com/l4ke-ai/flowsint/issues/25
# Only remove names from here. A new enricher comes with its tests.
PENDING = {
    "cidr_to_ips",
    "cryptowallet_to_nfts",
    "cryptowallet_to_transactions",
    "domain_to_asn",
    "domain_to_dehashed",
    "domain_to_dummy",
    "domain_to_history",
    "domain_to_ip",
    "domain_to_root_domain",
    "domain_to_subdomains",
    "domain_to_tls",
    "domain_to_website",
    "domain_to_whois",
    "domain_to_whois_history",
    "email_to_breaches",
    "email_to_device_hudsonrock",
    "email_to_domains",
    "email_to_gravatar",
    "email_to_intelligence",
    "email_to_username",
    "individual_to_domains",
    "individual_to_organization",
    "ip_to_asn",
    "ip_to_domain",
    "ip_to_dummy_domains",
    "ip_to_fraudscore",
    "ip_to_infos",
    "ip_to_intelligence",
    "ip_to_ports",
    "n8n_connector",
    "org_to_asn",
    "org_to_domains",
    "org_to_infos",
    "phone_to_device_hudsonrock",
    "username_to_dehashed",
    "username_to_device_hudsonrock",
    "username_to_socials_maigret",
    "username_to_socials_sherlock",
    "website_to_crawler",
    "website_to_domain",
    "website_to_links",
    "website_to_subdomains",
    "website_to_text",
    "website_to_webtrackers",
}


def registered():
    return {e["name"] for e in ENRICHER_REGISTRY.list()}


def with_tests():
    return {
        path.stem.removeprefix("test_")
        for path in HERE.glob("test_*.py")
        if re.search(r"\b(run_pipeline|scan)\(", path.read_text())
    }


def test_every_enricher_has_tests():
    missing = registered() - with_tests() - PENDING
    assert not missing, f"add tests/enrichers/test_<name>.py for: {sorted(missing)}"


def test_pending_list_is_up_to_date():
    stale = PENDING & with_tests() | PENDING - registered()
    assert not stale, f"remove from PENDING: {sorted(stale)}"


def test_every_enricher_module_is_loaded():
    """load_all_enrichers() only prints a warning when an import fails, so a
    broken module would silently drop its enricher from the application."""
    package = Path(flowsint_enrichers.__path__[0])
    declared = {
        ".".join(path.relative_to(package.parent).with_suffix("").parts)
        for path in package.rglob("*.py")
        if re.search(r"^@flowsint_enricher\b", path.read_text(), re.MULTILINE)
    }
    assert declared == {e["module"] for e in ENRICHER_REGISTRY.list()}
