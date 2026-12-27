"""Recognize WHOIS values that stand in place of the owner of a domain."""

from typing import Optional

# Compared with the letters of the value only, so that one entry covers a name
# ("Domains By Proxy, LLC") and an address (x@domainsbyproxy.com).
#
# The word "privacy" alone is no sign: Privacy International is a real owner.
_ANYWHERE = (
    # ICANN asks for text similar to "REDACTED FOR PRIVACY", Cloudflare writes
    # "DATA REDACTED": https://developers.cloudflare.com/registrar/
    "redacted",
    "anonymised",
    "anonymized",
    "dataprotected",
    "statutorymasking",
    "gdprmasked",
    # Services that register domains in their own name:
    # https://en.wikipedia.org/wiki/Domain_privacy
    "domainsbyproxy",
    "withheldforprivacy",
    "whoisguard",
    "whoisprivacy",
    "contactprivacyinc",
    "perfectprivacyllc",
    "superprivacyservice",
    "privacyguardian",
    "privacyprotectllc",
    "privacyprotectorg",
    "privacyprotectionservice",
    "identityprotectionservice",
)
_WHOLE_VALUE = {
    "notdisclosed",
    "privateperson",
    "privateregistration",
    "registrationprivate",
}


def is_hidden(value: object) -> bool:
    """Whether WHOIS shows a placeholder or a privacy service, not the owner."""
    letters = "".join(char for char in str(value or "").lower() if char.isalpha())
    return letters in _WHOLE_VALUE or any(sign in letters for sign in _ANYWHERE)


def shown(value: object) -> Optional[str]:
    """The value as a text, None for an empty or a hidden one."""
    return str(value) if value and not is_hidden(value) else None
