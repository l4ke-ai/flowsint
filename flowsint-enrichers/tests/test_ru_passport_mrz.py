"""The machine-readable zone. EXAMPLE is the invented passport of the FMS order."""

import pytest

from flowsint_enrichers.ru_passport_mrz import NumberCheck, check_number, zone_number

UPPER = "PNRUSIVANOV<<IVAN<IVANOVI3<<<<<<<<<<<<<<<<<<"
EXAMPLE = "4601234561RUS5105092M<<<<<<<1100620770120<34"


def test_example_of_the_order():
    assert zone_number(f"{UPPER}\n{EXAMPLE}") == "4601123456"


def test_every_single_wrong_digit_is_caught():
    places = [place for place, char in enumerate(EXAMPLE) if char.isdigit()]
    assert len(places) == 32
    for place in places:
        for digit in set("0123456789") - {EXAMPLE[place]}:
            broken = EXAMPLE[:place] + digit + EXAMPLE[place + 1 :]
            assert zone_number(broken) is None, broken


@pytest.mark.parametrize(
    "line",
    [
        "4601234561RUS5105092M<<<<<<1100620770120<34",  # a filler is lost
        "4601234561RUS5105092M<<<K<<<1100620770120K34",  # fillers read as letters
        "4601234561 RUS 5105092M<<<<<<<1100620770120 < 34",
        "4601234561RUS5105092M<<<<<<<110062077012034",
    ],
)
def test_misread_fillers_do_not_matter(line):
    assert zone_number(line) == "4601123456"


@pytest.mark.parametrize(
    "zone",
    [
        None,
        "",
        UPPER,
        "6212345672RUS5105092M2106205<<<<<<<<<<<<<<06",  # travel passport
        EXAMPLE[:-1],
        "1" + EXAMPLE,
        f"{EXAMPLE}\n{EXAMPLE}",
        EXAMPLE.replace("4601", "46O1"),  # a letter is not turned into a digit
    ],
)
def test_other_text_gives_no_number(zone):
    assert zone_number(zone) is None
    assert check_number("4601123456", zone) is NumberCheck.UNCHECKED


def test_check_number():
    assert check_number("4601123456", EXAMPLE) is NumberCheck.CONFIRMED
    assert check_number("4604123456", EXAMPLE) is NumberCheck.MISMATCH
