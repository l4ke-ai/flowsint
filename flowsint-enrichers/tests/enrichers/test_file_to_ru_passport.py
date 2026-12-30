"""FileToRuPassport: parsing, path safety and the HTTP call (synthetic data only).

The recognition service is replaced by httpx.MockTransport; names, dates and
numbers below are invented.
"""

from unittest.mock import MagicMock

import httpx
import pytest

from flowsint_enrichers import ENRICHER_REGISTRY
from flowsint_enrichers.file import to_ru_passport as mod
from flowsint_enrichers.file.to_ru_passport import (
    FileToRuPassport,
    ParsedPassport,
    PassportScanError,
    parse_passport,
    resolve_scan_path,
)
from flowsint_enrichers.ru_passport_mrz import NumberCheck
from flowsint_types.file import File
from flowsint_types.identifier import Identifier
from flowsint_types.individual import Individual

SURNAME, NAME, PATRONYMIC = "ТЕСТОВ", "ТЕСТ", "ТЕСТОВИЧ"
NUMBER = "4510 123456"
# The same invented passport: 4510 123456, born 01.02.1990
ZONE = "PNRUSTESTOV<<TEST<TESTOVI3<<<<<<<<<<<<<<<<<<\n4511234569RUS9002018M<<<<<<<0150305000001<94"


def field(name, value, conf=0.95, normalized=None):
    item = {"name": name, "value": value, "conf": conf}
    if normalized:
        item["normalized"] = normalized
    return item


def payload(**overrides):
    body = {
        "doc_type": "INTPASSPORT_2011",
        "doc_conf": 0.99,
        "recognised": True,
        "fields": [
            field("Last_name_ru", SURNAME),
            field("First_name_ru", NAME),
            field("Middle_name_ru", PATRONYMIC),
            field("Birth_date", "01 ФЕВ 1990", normalized="01.02.1990"),
            field("Sex_ru", "МУЖ."),
            field("Licence_number", NUMBER),
        ],
    }
    body.update(overrides)
    return body


# ---------------------------------------------------------------------------
# Registry wiring
# ---------------------------------------------------------------------------
def test_registered_with_expected_metadata():
    enricher = ENRICHER_REGISTRY.get_enricher("file_to_ru_passport", "1", "1")
    assert enricher.name() == "file_to_ru_passport"
    assert FileToRuPassport.category() == "File"
    assert FileToRuPassport.key() == "filename"
    assert FileToRuPassport.input_schema()["type"] == "File"
    assert FileToRuPassport.output_schema()["type"] == "Individual"


# ---------------------------------------------------------------------------
# parse_passport
# ---------------------------------------------------------------------------
def test_parse_full_passport():
    parsed = parse_passport(payload())
    person = parsed.individual
    assert (person.last_name, person.first_name, person.middle_name) == (
        SURNAME,
        NAME,
        PATRONYMIC,
    )
    assert person.full_name == f"{SURNAME} {NAME} {PATRONYMIC}"
    assert person.birth_date == "1990-02-01"
    assert person.gender == "male"
    assert parsed.identifier.value == "4510123456"
    assert parsed.identifier.scheme == "passport_ru"
    assert parsed.identifier.country == "RU"
    assert parsed.skipped_low_confidence == 0


def test_normalized_value_wins_over_raw_value():
    body = payload(fields=[field("Last_name_ru", "T3СТОВ", normalized=SURNAME)])
    assert parse_passport(body).individual.last_name == SURNAME


def test_low_confidence_fields_are_dropped_not_guessed():
    body = payload(
        fields=[
            field("Last_name_ru", SURNAME),
            field("First_name_ru", NAME, conf=0.3),
            field("Birth_date", "x", conf=0.1, normalized="01.02.1990"),
            field("Licence_number", NUMBER, conf=0.2),
        ]
    )
    parsed = parse_passport(body, min_confidence=0.6)
    assert parsed.individual.first_name is None
    assert parsed.individual.birth_date is None
    assert parsed.individual.full_name == SURNAME
    assert parsed.identifier is None
    assert parsed.skipped_low_confidence == 3


def test_no_individual_without_name_fields():
    body = payload(fields=[field("Licence_number", NUMBER)])
    parsed = parse_passport(body)
    assert parsed.individual is None
    assert parsed.identifier is not None


@pytest.mark.parametrize("raw", ["4510 12345", "4510 1234567", "AB CD", ""])
def test_identifier_needs_exactly_ten_digits(raw):
    body = payload(
        fields=[field("Last_name_ru", SURNAME), field("Licence_number", raw)]
    )
    assert parse_passport(body).identifier is None


@pytest.mark.parametrize(
    "sex,expected",
    [
        ("ЖЕН.", "female"),
        ("МУЖ", "male"),
        ("М", "male"),
        ("Ж", "female"),
        ("???", None),
    ],
)
def test_gender(sex, expected):
    body = payload(fields=[field("Last_name_ru", SURNAME), field("Sex_ru", sex)])
    assert parse_passport(body).individual.gender == expected


@pytest.mark.parametrize("raw", ["1990-02-01", "01/02/1990", "01 ФЕВ 1990"])
def test_unparseable_birth_date_is_left_empty(raw):
    body = payload(fields=[field("Last_name_ru", SURNAME), field("Birth_date", raw)])
    assert parse_passport(body).individual.birth_date is None


@pytest.mark.parametrize(
    "overrides",
    [{"doc_type": "DL_2011"}, {"doc_type": ""}, {"recognised": False}],
)
def test_other_documents_and_failures_are_rejected(overrides):
    with pytest.raises(PassportScanError, match="not a recognised"):
        parse_passport(payload(**overrides))


def test_all_passport_generations_are_accepted():
    assert parse_passport(payload(doc_type="INTPASSPORT_1997")).individual


# ---------------------------------------------------------------------------
# The number against the machine-readable zone
# ---------------------------------------------------------------------------
def with_zone(number=NUMBER, zone=ZONE, conf=0.75):
    return payload(
        fields=[
            field("Last_name_ru", SURNAME),
            field("Licence_number", number),
            field("MRZ", zone, conf=conf),
        ]
    )


def test_number_that_matches_the_zone_is_confirmed():
    parsed = parse_passport(with_zone())
    assert parsed.number_check is NumberCheck.CONFIRMED
    assert parsed.identifier.value == "4510123456"


def test_one_read_as_four_is_not_added():
    parsed = parse_passport(with_zone(number="4540 123456"))
    assert parsed.number_check is NumberCheck.MISMATCH
    assert parsed.identifier is None
    assert parsed.individual.last_name == SURNAME


def test_unreadable_zone_leaves_the_number_unchecked():
    for zone in ("", ZONE.replace("RUS9002", "RUS9802"), ZONE.splitlines()[0]):
        parsed = parse_passport(with_zone(zone=zone))
        assert parsed.number_check is NumberCheck.UNCHECKED
        assert parsed.identifier.value == "4510123456"
    assert parse_passport(payload()).number_check is NumberCheck.UNCHECKED


def test_check_digits_are_enough_for_a_zone_of_low_confidence():
    parsed = parse_passport(with_zone(conf=0.1), min_confidence=0.6)
    assert parsed.number_check is NumberCheck.CONFIRMED


def test_no_number_nothing_to_check():
    parsed = parse_passport(with_zone(number="4510 12345"))
    assert (parsed.identifier, parsed.number_check) == (None, None)


# ---------------------------------------------------------------------------
# resolve_scan_path
# ---------------------------------------------------------------------------
def make_scan(tmp_path, name="scan.jpg", data=b"jpeg"):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_scan_inside_input_dir_is_accepted(tmp_path):
    scan = make_scan(tmp_path)
    file = File(filename="scan.jpg", path=str(scan))
    assert resolve_scan_path(file, str(tmp_path), "sketch") == scan.resolve()


def test_filename_only_is_looked_up_in_input_dir(tmp_path):
    scan = make_scan(tmp_path)
    assert (
        resolve_scan_path(File(filename="scan.jpg"), str(tmp_path), "sketch")
        == scan.resolve()
    )


def test_path_outside_input_dir_is_refused(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = make_scan(outside, "secret.jpg")
    inside = tmp_path / "in"
    inside.mkdir()
    with pytest.raises(PassportScanError, match="outside"):
        resolve_scan_path(
            File(filename="x.jpg", path=str(secret)), str(inside), "sketch"
        )


def test_parent_traversal_in_path_is_refused(tmp_path):
    inside = tmp_path / "in"
    inside.mkdir()
    make_scan(tmp_path, "secret.jpg")
    file = File(filename="x.jpg", path=str(inside / ".." / "secret.jpg"))
    with pytest.raises(PassportScanError, match="outside"):
        resolve_scan_path(file, str(inside), "sketch")


def test_traversal_in_filename_cannot_escape(tmp_path):
    inside = tmp_path / "in"
    inside.mkdir()
    make_scan(tmp_path, "secret.jpg")
    with pytest.raises(PassportScanError, match="not found"):
        resolve_scan_path(File(filename="../secret.jpg"), str(inside), "sketch")


def test_symlink_escaping_the_dir_is_refused(tmp_path):
    inside = tmp_path / "in"
    inside.mkdir()
    secret = make_scan(tmp_path, "secret.jpg")
    link = inside / "link.jpg"
    link.symlink_to(secret)
    with pytest.raises(PassportScanError, match="outside"):
        resolve_scan_path(
            File(filename="link.jpg", path=str(link)), str(inside), "sketch"
        )


def test_non_image_is_refused(tmp_path):
    make_scan(tmp_path, "scan.pdf")
    with pytest.raises(PassportScanError, match="must be a .jpeg, .jpg, .png file"):
        resolve_scan_path(File(filename="scan.pdf"), str(tmp_path), "sketch")


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(PassportScanError, match="not found"):
        resolve_scan_path(File(filename="nope.jpg"), str(tmp_path), "sketch")


def test_oversized_scan_is_refused(tmp_path, monkeypatch):
    make_scan(tmp_path, data=b"12345")
    monkeypatch.setattr(mod, "MAX_SCAN_BYTES", 4)
    with pytest.raises(PassportScanError, match="larger than"):
        resolve_scan_path(File(filename="scan.jpg"), str(tmp_path), "sketch")


# ---------------------------------------------------------------------------
# scan(): HTTP behaviour against a mocked service
# ---------------------------------------------------------------------------
@pytest.fixture
def service(monkeypatch, tmp_path):
    """Mock the recognition service; `service.respond` sets its reply."""
    make_scan(tmp_path)
    monkeypatch.setenv("RUDOCS_INPUT_DIR", str(tmp_path))
    monkeypatch.setenv("RUDOCS_URL", "http://rudocs.test:8002/")
    monkeypatch.delenv("RUDOCS_API_KEY", raising=False)

    class Service:
        requests: list = []
        respond = staticmethod(lambda request: httpx.Response(200, json=payload()))

    def handler(request):
        Service.requests.append(request)
        return Service.respond(request)

    Service.requests = []
    real = httpx.AsyncClient
    seen = {}

    def client_factory(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(mod.httpx, "AsyncClient", client_factory)
    Service.client_kwargs = seen
    return Service


@pytest.fixture
def logs(monkeypatch):
    """Record what the enricher logs (the module binds Logger at import time)."""

    class Recorder:
        messages: list = []

        @classmethod
        def _add(cls, sketch_id, message):
            cls.messages.append(message["message"])

        info = warn = error = _add

    Recorder.messages = []
    monkeypatch.setattr(mod, "Logger", Recorder)
    return Recorder.messages


def make_enricher(params=None):
    return FileToRuPassport(sketch_id="s", scan_id="t", params=params or {})


@pytest.mark.asyncio
async def test_scan_returns_individual_and_remembers_identifier(service):
    enricher = make_enricher()
    results = await enricher.scan([File(filename="scan.jpg")])
    assert [r.full_name for r in results] == [f"{SURNAME} {NAME} {PATRONYMIC}"]
    (_, individual, parsed) = enricher.passport_mapping[0]
    assert individual is results[0]
    assert parsed.identifier.value == "4510123456"


@pytest.mark.asyncio
async def test_request_goes_to_recognize_without_images_or_proxy(service):
    await make_enricher().scan([File(filename="scan.jpg")])
    (request,) = service.requests
    assert str(request.url) == "http://rudocs.test:8002/api/v1/recognize"
    assert "images" not in request.url.query.decode()
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b"jpeg" in request.content
    assert "x-api-key" not in request.headers
    assert service.client_kwargs["trust_env"] is False


@pytest.mark.asyncio
async def test_api_key_is_sent_when_configured(service):
    enricher = make_enricher({"RUDOCS_API_KEY": "rdk_test"})
    await enricher.scan([File(filename="scan.jpg")])
    assert service.requests[0].headers["x-api-key"] == "rdk_test"


@pytest.mark.asyncio
async def test_min_confidence_param_is_applied(service):
    service.respond = lambda r: httpx.Response(
        200, json=payload(fields=[field("Last_name_ru", SURNAME, conf=0.7)])
    )
    strict = await make_enricher({"min_confidence": 0.9}).scan(
        [File(filename="scan.jpg")]
    )
    lenient = await make_enricher({"min_confidence": 0.5}).scan(
        [File(filename="scan.jpg")]
    )
    assert strict == [] and len(lenient) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 404, 500])
async def test_http_errors_yield_no_results(service, logs, status):
    service.respond = lambda r: httpx.Response(status, text=f"{SURNAME} leaked")
    assert await make_enricher().scan([File(filename="scan.jpg")]) == []
    out = " ".join(logs)
    assert f"HTTP {status}" in out
    assert SURNAME not in out  # response bodies are never logged


@pytest.mark.asyncio
async def test_unreachable_service_yields_no_results(service, logs):
    def boom(request):
        raise httpx.ConnectError("refused")

    service.respond = boom
    assert await make_enricher().scan([File(filename="scan.jpg")]) == []
    assert "unreachable" in " ".join(logs)


@pytest.mark.asyncio
async def test_non_json_reply_yields_no_results(service):
    service.respond = lambda r: httpx.Response(200, text="<html>")
    assert await make_enricher().scan([File(filename="scan.jpg")]) == []


@pytest.mark.asyncio
async def test_not_a_passport_yields_no_results(service):
    service.respond = lambda r: httpx.Response(200, json=payload(doc_type="DL_2011"))
    assert await make_enricher().scan([File(filename="scan.jpg")]) == []


@pytest.mark.asyncio
async def test_personal_values_are_never_logged(service, logs):
    for number in (NUMBER, "4540 123456"):
        body = with_zone(number=number)
        body["fields"] += payload()["fields"][:-1]
        service.respond = lambda r, body=body: httpx.Response(200, json=body)
        await make_enricher().scan([File(filename="scan.jpg")])
    out = " ".join(logs)
    assert "number=confirmed" in out and "number=mismatch" in out
    for value in (SURNAME, NAME, PATRONYMIC, "4510", "4540", "123456", "1990", "PNRUS"):
        assert value not in out
    assert "read passport" in out


@pytest.mark.asyncio
async def test_bad_file_does_not_stop_the_batch(service):
    files = [File(filename="missing.jpg"), File(filename="scan.jpg")]
    results = await make_enricher().scan(files)
    assert len(results) == 1


@pytest.mark.asyncio
async def test_service_url_cannot_be_overridden_by_params(service):
    enricher = make_enricher({"RUDOCS_URL": "http://169.254.169.254"})
    await enricher.scan([File(filename="scan.jpg")])
    assert service.requests[0].url.host == "rudocs.test"


# ---------------------------------------------------------------------------
# postprocess(): graph wiring
# ---------------------------------------------------------------------------
def wired_enricher(identifier, number_check=None):
    enricher = make_enricher()
    enricher._graph_service = MagicMock()
    enricher.create_node = MagicMock()
    enricher.create_relationship = MagicMock()
    enricher.log_graph_message = MagicMock()
    file = File(filename="scan.jpg")
    person = Individual(
        first_name=NAME, last_name=SURNAME, full_name=f"{SURNAME} {NAME}"
    )
    parsed = ParsedPassport(person, identifier, 0, number_check)
    enricher.passport_mapping = [(file, person, parsed)]
    return enricher, file, person


def test_postprocess_links_person_file_and_identifier():
    ident = Identifier(value="4510123456", scheme="passport_ru", country="RU")
    enricher, file, person = wired_enricher(ident, NumberCheck.UNCHECKED)
    enricher.postprocess([person])
    labels = [c.args[2] for c in enricher.create_relationship.call_args_list]
    assert labels == ["EXTRACTED_FROM", "HAS_IDENTIFIER"]
    assert enricher.create_node.call_count == 3
    # The service is sure of a wrong number too
    assert "Compare the number" in enricher.log_graph_message.call_args.args[0]


def test_postprocess_without_identifier_adds_no_identifier_edge():
    enricher, _, person = wired_enricher(None)
    enricher.postprocess([person])
    labels = [c.args[2] for c in enricher.create_relationship.call_args_list]
    assert labels == ["EXTRACTED_FROM"]
    assert enricher.create_node.call_count == 2
    assert "number" not in enricher.log_graph_message.call_args.args[0]


def test_postprocess_says_the_number_is_confirmed():
    ident = Identifier(value="4510123456", scheme="passport_ru", country="RU")
    enricher, _, person = wired_enricher(ident, NumberCheck.CONFIRMED)
    enricher.postprocess([person])
    message = enricher.log_graph_message.call_args.args[0]
    assert "matches the machine-readable zone" in message
    assert "Compare" not in message


def test_postprocess_does_not_add_a_mismatched_number():
    enricher, _, person = wired_enricher(None, NumberCheck.MISMATCH)
    enricher.postprocess([person])
    labels = [c.args[2] for c in enricher.create_relationship.call_args_list]
    assert labels == ["EXTRACTED_FROM"]
    assert "NOT added" in enricher.log_graph_message.call_args.args[0]


def test_postprocess_is_a_noop_without_graph_service():
    enricher, _, person = wired_enricher(None)
    enricher._graph_service = None
    assert enricher.postprocess([person]) == [person]
    enricher.create_node.assert_not_called()


@pytest.mark.asyncio
async def test_default_params_pass_the_core_params_validation():
    """execute() runs async_init() first; core validates every param as a string.

    A numeric default (0.6) made it raise, and execute() swallowed that and
    returned [] — so the enricher silently did nothing outside the unit tests.
    """
    enricher = make_enricher()
    await enricher.async_init()
    assert float(enricher.params["min_confidence"]) == mod.DEFAULT_MIN_CONFIDENCE


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(0.4, 0.4), ("0.4", 0.4), ("0,4", 0.4), (" 1 ", 1.0), ("0", 0.0)],
)
def test_parse_min_confidence_accepts_dot_comma_and_numbers(raw, expected):
    assert mod.parse_min_confidence(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "", "1,5", "-0.1", None])
def test_parse_min_confidence_rejects_garbage_and_out_of_range(raw):
    with pytest.raises(ValueError):
        mod.parse_min_confidence(raw)


def test_min_confidence_is_a_text_param_so_the_ui_accepts_fractions():
    schema = {p["name"]: p for p in FileToRuPassport.get_params_schema()}
    assert schema["min_confidence"]["type"] == "string"
