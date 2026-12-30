"""All people, courts and cases here are invented."""

import asyncio
from typing import Any

import pytest

from flowsint_core.core.enums import EventLevel
from flowsint_core.core.mcp_client import (
    McpAuthError,
    McpConnection,
    McpTimeoutError,
    McpToolError,
)
from flowsint_enrichers.individual import to_court_cases
from flowsint_enrichers.individual.to_court_cases import (
    Case,
    IndividualToCourtCases,
    parse_article,
    parse_regions,
    relations,
)
from flowsint_types.individual import Individual
from tests.fakes import failures, run_pipeline

NAME = "Выдуманный Пётр Иванович"
COURT = "Несуществующий районный суд"
ARGUMENTS = "participant_name regions field instances article"
TOKEN = {"MCP_SUDRF_TOKEN": "invented-token-0001"}


def row(**changes: Any) -> dict[str, Any]:
    return {
        "court": COURT,
        "caseNumber": "1-2/2025",
        "entryDate": "01.02.2025",
        "participants": NAME,
        "articles": "ст.159 ч.1",
        "status": "Вынесен приговор",
        "link": "http://sud.example/case?id=1",
        "participantMatch": "EXACT",
        "articleMatch": None,
        "instance": "FIRST",
        "cui": "00RS0000-01-2025-000001-01",
        "people": [{"name": NAME, "role": "Подсудимый", "articles": "ст.159 ч.1"}],
        **changes,
    }


def check(issue="SUCCESS", severity="ok", court=COURT):
    return {"court": court, "issue": issue, "severity": severity, "description": ""}


@pytest.fixture
def sudrf(mcp, monkeypatch):
    monkeypatch.setenv("MCP_SERVERS", f"sudrf={mcp.url}")

    def prepare(*rows, checks=None, blocked=None):
        done = {"taskId": "t1", "blockedReason": blocked}
        mcp.reply("search_cases", ARGUMENTS, done)
        mcp.resource("sudrf://search/t1/results", {"rows": list(rows)})
        mcp.resource("sudrf://search/t1/courts", checks or [check()])
        return mcp

    return prepare


@pytest.fixture
def make(make_enricher):
    def build(**params):
        params = {"regions": "77", **params}
        return make_enricher(IndividualToCourtCases, TOKEN, params)

    return build


def person(**fields):
    return Individual(**(fields or {"full_name": NAME}))


@pytest.mark.asyncio
async def test_a_case_is_a_candidate_with_its_court(sudrf, graph, make):
    server = sudrf(row())
    [case] = await run_pipeline(make(), person())

    assert server.calls == [
        (
            "search_cases",
            {
                "participant_name": NAME,
                "regions": [77],
                "field": "CRIMINAL",
                "instances": ["FIRST"],
            },
        )
    ]
    title = f"Дело 1-2/2025, {COURT}"
    assert (
        case.model_dump(exclude_none=True).items()
        >= {
            "nodeLabel": title,
            "nodeKey": f"sudrf:{COURT}|1-2/2025",
            "doc_type": "court_case",
            "source": "sudrf.ru",
            "source_url": "http://sud.example/case?id=1",
            "created_date": "01.02.2025",
            "status": "Вынесен приговор",
            "case_number": "1-2/2025",
            "case_uid": "00RS0000-01-2025-000001-01",
            "participants": [f"{NAME}, Подсудимый, ст.159 ч.1"],
            "searched_name": NAME,
            "name_match": "EXACT",
        }.items()
    )
    assert graph.edges == [
        (NAME, "POSSIBLE_DEFENDANT", title),
        (title, "HEARD_IN", COURT),
    ]


@pytest.mark.asyncio
async def test_parameters_reach_the_server(sudrf, make):
    server = sudrf()
    enricher = make(regions="77, 50 77", instance="APPELLATION", article="159.2")
    given = person(last_name="Выдуманный", first_name="Пётр", full_name="Пётр В.")
    assert await run_pipeline(enricher, given) == []
    [(_, arguments)] = server.calls
    assert arguments == {
        "participant_name": "Выдуманный Пётр",
        "regions": [50, 77],
        "field": "CRIMINAL",
        "instances": ["APPELLATION"],
        "article": {"kind": "criminal", "article": 159, "sub_article": 2},
    }


@pytest.mark.parametrize(
    ("role", "relation"),
    [
        ("Подсудимый", "POSSIBLE_DEFENDANT"),
        ("ОСУЖДЁННЫЙ", "POSSIBLE_DEFENDANT"),
        ("Лицо, привлекаемое к ответственности", "POSSIBLE_DEFENDANT"),
        ("Истец", "POSSIBLE_PLAINTIFF"),
        ("Административный истец", "POSSIBLE_PLAINTIFF"),
        ("Ответчик", "POSSIBLE_RESPONDENT"),
        ("Судья", "POSSIBLE_JUDGE"),
        ("Третье лицо", "POSSIBLE_PARTICIPANT"),
        ("", "POSSIBLE_PARTICIPANT"),
    ],
)
def test_the_role_names_the_relation(role, relation):
    case = Case(**row(people=[{"name": "ВЫДУМАННЫЙ П.И.", "role": role}]))
    assert relations(case, NAME) == [relation]


def test_the_role_of_another_person_is_not_taken():
    other = {"name": "Посторонний П.И.", "role": "Подсудимый"}
    judge = {"name": "Выдуманный П.И.", "role": "Судья"}
    assert relations(Case(**row(people=[other, judge])), NAME) == ["POSSIBLE_JUDGE"]
    assert relations(Case(**row(people=[other])), NAME) == ["POSSIBLE_PARTICIPANT"]
    assert relations(Case(**row(people=[])), NAME) == ["POSSIBLE_PARTICIPANT"]


@pytest.mark.parametrize(
    ("published", "same"),
    [
        ("Выдуманный Пётр Иванович", True),
        ("ВЫДУМАННЫЙ ПЕТР", True),
        ("Выдуманный П. И.", True),
        ("Выдуманный П.", True),
        ("Выдуманный", True),
        ("Выдуманный (Прежний) Пётр Иванович", True),
        ("Выдуманный (Прежний) Сергей Иванович", False),
        ("Выдуманный Сергей Иванович", False),
        ("Выдуманный Пётр Олегович", False),
        ("Выдуманный С.И.", False),
        ("Выдуманный П.О.", False),
    ],
)
def test_the_role_of_a_namesake_is_not_taken(published, same):
    case = Case(**row(people=[{"name": published, "role": "Подсудимый"}]))
    expected = "POSSIBLE_DEFENDANT" if same else "POSSIBLE_PARTICIPANT"
    assert relations(case, NAME) == [expected]


def test_the_full_name_is_preferred_to_the_same_initials():
    victim = {"name": NAME, "role": "Потерпевший"}
    relative = {"name": "Выдуманный П.И.", "role": "Подсудимый"}
    assert relations(Case(**row(people=[relative, victim])), NAME) == [
        "POSSIBLE_PARTICIPANT"
    ]


def test_without_a_patronymic_every_bearer_of_the_name_is_possible():
    victim = {"name": "Выдуманный Пётр", "role": "Потерпевший"}
    accused = {"name": NAME, "role": "Подсудимый"}
    case = Case(**row(people=[victim, accused]))
    assert relations(case, "Выдуманный Пётр") == [
        "POSSIBLE_PARTICIPANT",
        "POSSIBLE_DEFENDANT",
    ]


@pytest.mark.asyncio
async def test_namesakes_are_not_merged_and_a_case_is_not_repeated(sudrf, graph, make):
    sudrf(row())
    for _ in range(2):
        await run_pipeline(make(), Individual(full_name=NAME, nodeKey="one"))
    await run_pipeline(make(), Individual(full_name=NAME, nodeKey="two"))
    keys = {(type(n).__name__, n.nodeKey) for n in graph.nodes if n.nodeKey}
    assert keys == {
        ("Individual", "one"),
        ("Individual", "two"),
        ("Document", f"sudrf:{COURT}|1-2/2025"),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("match", ["UNVERIFIED", None])
@pytest.mark.parametrize("params, added", [({}, 1), ({"unverified": "yes"}, 2)])
async def test_cases_with_hidden_names_are_added_only_on_request(
    sudrf, make, log_records, params, added, match
):
    """Courts search by the surname: all its bearers would be tied to one person."""
    hidden = row(caseNumber="1-3/2025", participantMatch=match, people=[])
    sudrf(row(participantMatch="PROBABLE"), hidden)

    assert len(await run_pipeline(make(**params), person())) == added

    told = [r for r in log_records if "1 cases are not added" in str(r)]
    assert len(told) == 2 - added
    assert failures(log_records) == []


@pytest.mark.asyncio
async def test_no_cases_is_a_success(sudrf, make):
    sudrf()
    enricher = make()
    assert await enricher.execute([person()]) == []
    assert enricher.outcome == EventLevel.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rows", "outcome"), [([], EventLevel.FAILED), ([row()], EventLevel.WARNING)]
)
async def test_courts_without_an_answer_are_reported(
    sudrf, make, log_records, rows, outcome
):
    captcha = check("CAPTCHA", "warning", "Суд с капчей")
    broken = [check("CONNECTION_ERROR", "error", f"Суд {n}") for n in range(12)]
    sudrf(*rows, checks=[check(), captcha, *broken])
    enricher = make()
    await enricher.execute([person()])
    assert enricher.outcome == outcome
    [message] = [m for m in failures(log_records) if "incomplete" in m]
    assert "13 of 14 courts" in message
    assert "Суд с капчей: manual CAPTCHA input is needed" in message
    assert "Суд 0: CONNECTION_ERROR" in message
    assert "and 3 more" in message


@pytest.mark.asyncio
async def test_a_blocked_search_is_an_error(sudrf, make, log_records):
    sudrf(row(), blocked=f"{COURT}: HTTP 429")
    enricher = make()
    await enricher.execute([person()])
    assert enricher.outcome == EventLevel.WARNING
    assert any("HTTP 429" in message for message in failures(log_records))


@pytest.mark.asyncio
async def test_a_timeout_keeps_what_was_found(
    sudrf, graph, make, log_records, monkeypatch
):
    sudrf(row())

    async def call(*args, **kwargs):
        raise McpTimeoutError("no answer", "t1")

    monkeypatch.setattr(McpConnection, "call", call)
    enricher = make()
    assert len(await enricher.execute([person()])) == 1
    assert enricher.outcome == EventLevel.WARNING
    assert any("took too long" in message for message in failures(log_records))
    assert graph.edges


@pytest.mark.asyncio
@pytest.mark.parametrize("task_id, found", [("t1", 1), (None, 0)])
async def test_a_stopped_search_keeps_what_was_found(
    sudrf, graph, make, monkeypatch, task_id, found
):
    sudrf(row())
    waits = asyncio.Event()

    async def call(self, *args, **kwargs):
        self._tasks.task_id = task_id
        waits.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(McpConnection, "call", call)
    run = asyncio.create_task(make().execute([person()]))
    await waits.wait()
    run.cancel()

    with pytest.raises(asyncio.CancelledError):
        await run
    assert len([edge for edge in graph.edges if edge[1] == "HEARD_IN"]) == found


def test_the_search_ends_before_celery_kills_the_run():
    from flowsint_core.core.celery import celery

    assert to_court_cases.SEARCH_TIMEOUT < celery.conf.task_time_limit - 600


@pytest.mark.asyncio
async def test_a_busy_server_fails_the_run(mcp, monkeypatch, make):
    monkeypatch.setenv("MCP_SERVERS", f"sudrf={mcp.url}")
    mcp.fail("search_cases", ARGUMENTS, "BUSY: another search is running")
    with pytest.raises(McpToolError, match="BUSY"):
        await run_pipeline(make(), person())


@pytest.mark.asyncio
async def test_a_refused_token_fails_the_run(mcp, monkeypatch, make):
    monkeypatch.setenv("MCP_SERVERS", f"sudrf={mcp.url}")
    mcp.token = "another-token-0002"
    with pytest.raises(McpAuthError):
        await run_pipeline(make(), person())
    mcp.token = TOKEN["MCP_SUDRF_TOKEN"]
    mcp.fail("search_cases", ARGUMENTS, "BUSY")
    with pytest.raises(McpToolError):
        await run_pipeline(make(), person())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("params", "given", "reason"),
    [
        ({"regions": "Москва"}, {}, "region codes"),
        ({"regions": "77, 0"}, {}, "region codes"),
        ({"article": "159 ч.1"}, {}, "159 or 159.2"),
        ({"article": "159", "field": "CIVIL"}, {}, "only with criminal"),
        ({}, {"full_name": "Выдуманный"}, "first name"),
    ],
)
async def test_bad_parameters_are_explained(sudrf, make, params, given, reason):
    server = sudrf()
    with pytest.raises(ValueError, match=reason):
        await run_pipeline(make(**params), person(**given))
    assert server.calls == []


def test_parsers():
    assert parse_regions("50;77") == [50, 77]
    assert parse_article("159") == {
        "kind": "criminal",
        "article": 159,
        "sub_article": 0,
    }
    assert parse_article("") is None


@pytest.mark.asyncio
async def test_token_of_the_installation_is_used_without_one_in_the_vault(
    sudrf, make_enricher, monkeypatch
):
    sudrf(row()).token = TOKEN["MCP_SUDRF_TOKEN"]
    monkeypatch.setenv("MCP_SUDRF_TOKEN", TOKEN["MCP_SUDRF_TOKEN"])
    enricher = make_enricher(IndividualToCourtCases, {}, {"regions": "77"})
    assert len(await run_pipeline(enricher, person())) == 1

    monkeypatch.setenv("MCP_SUDRF_TOKEN", "")
    enricher = make_enricher(IndividualToCourtCases, {}, {"regions": "77"})
    with pytest.raises(McpAuthError):
        await run_pipeline(enricher, person())
