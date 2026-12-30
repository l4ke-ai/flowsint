"""Check the number of a Russian internal passport against its machine-readable zone.

Passports issued since 1 July 2011 repeat the number at the bottom of the photo page,
in a line with check digits. Layout: FMS order No. 279 of 30.06.2011, later annex 8 to
MVD order No. 851 of 13.11.2017. The line has the first three digits of the series, the
six digits of the number and, further on, the last digit of the series.

The text here is personal data: nothing in this module logs it or puts it in an error.
"""

import re
from enum import Enum
from typing import Optional

# Between the sex and the last digit of the series there are only fillers; OCR may lose or
# misread some of them. A foreign-travel passport has an expiry date there and does not match.
_LINE_RE = re.compile(
    r"(?P<number>\d{9})(?P<number_check>\d)[A-Z]{3}(?P<born>\d{6})(?P<born_check>\d)[MF]"
    r"[^\d\n]+(?P<rest>\d{13})[^\d\n]?(?P<rest_check>\d)(?P<total_check>\d)",
    re.ASCII,
)
_WEIGHTS = (7, 3, 1)


class NumberCheck(str, Enum):
    CONFIRMED = "confirmed"  # both places of the page say the same
    MISMATCH = "mismatch"  # the zone is read right and has another number
    UNCHECKED = "unchecked"  # no zone, or its check digits do not match


def _check_digit(digits: str) -> str:
    return str(sum(int(d) * _WEIGHTS[i % 3] for i, d in enumerate(digits)) % 10)


def zone_number(zone: Optional[str]) -> Optional[str]:
    """Series and number (10 digits) from the zone, None unless every check digit matches."""
    lines = [re.sub(r"\s", "", line).upper() for line in (zone or "").splitlines()]
    found = [match for line in lines if (match := _LINE_RE.fullmatch(line))]
    if len(found) != 1:
        return None
    part = found[0].groupdict()
    # A filler counts as zero: one after `rest`, seven between the birth date and `rest`.
    number = part["number"] + part["number_check"]
    born = part["born"] + part["born_check"]
    rest = part["rest"] + "0"
    total = number + born + "0" * 7 + rest + part["rest_check"]
    if (
        _check_digit(part["number"]) != part["number_check"]
        or _check_digit(part["born"]) != part["born_check"]
        or _check_digit(rest) != part["rest_check"]
        or _check_digit(total) != part["total_check"]
    ):
        return None
    return part["number"][:3] + part["rest"][0] + part["number"][3:]


def check_number(number: str, zone: Optional[str]) -> NumberCheck:
    """Compare the printed number (10 digits) with the zone."""
    expected = zone_number(zone)
    if expected is None:
        return NumberCheck.UNCHECKED
    return NumberCheck.CONFIRMED if number == expected else NumberCheck.MISMATCH
