"""Court cases on sudrf.ru that mention a person, through the sudrf-mcp server.

A case is linked to the person as a candidate: courts publish names without
birth dates, so a match of the name does not prove that it is the same person.
See docs/court-cases-enricher.md.
"""

import asyncio
import os
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, RootModel

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.mcp_client import McpConnection, McpTimeoutError
from flowsint_core.core.vault import VaultProtocol
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.document import Document
from flowsint_types.individual import Individual
from flowsint_types.organization import Organization

SERVER = "sudrf"
# Less than the hour after which Celery kills a run: what was found must be saved
SEARCH_TIMEOUT = 40 * 60
READ_TIMEOUT = 30
MAX_NAMED_COURTS = 10

FIELDS = {
    "CRIMINAL": "Criminal",
    "CIVIL": "Civil",
    "ADMIN": "Administrative offences",
    "CAS": "Administrative (CAS)",
}
INSTANCES = {
    "FIRST": "First instance",
    "APPELLATION": "Appeal",
    "CASSATION": "Cassation",
}
# The first match wins. The words are parts of the roles as courts print them.
ROLES = (
    ("судья", "POSSIBLE_JUDGE"),
    ("подсудим", "POSSIBLE_DEFENDANT"),
    ("обвиняем", "POSSIBLE_DEFENDANT"),
    ("осужден", "POSSIBLE_DEFENDANT"),
    ("привлекаем", "POSSIBLE_DEFENDANT"),
    ("административный ответчик", "POSSIBLE_RESPONDENT"),
    ("ответчик", "POSSIBLE_RESPONDENT"),
    ("истец", "POSSIBLE_PLAINTIFF"),
)
OTHER_ROLE = "POSSIBLE_PARTICIPANT"
# What sudrf-mcp says when the case names a person like the searched one
NAME_IS_PUBLISHED = {"EXACT", "PROBABLE"}


class Person(BaseModel):
    name: str
    role: str = ""
    articles: str = ""


class Case(BaseModel):
    court: str
    caseNumber: str
    entryDate: str = ""
    status: str = ""
    link: str = ""
    participantMatch: Optional[str] = None
    instance: str = ""
    cui: str = ""
    people: List[Person] = []


class CourtCheck(BaseModel):
    court: str
    issue: str
    severity: str


class SearchDone(BaseModel):
    taskId: str
    blockedReason: Optional[str] = None


class Cases(BaseModel):
    rows: List[Case]


class CourtChecks(RootModel[List[CourtCheck]]):
    pass


def person_name(person: Individual) -> str:
    """Surname first, as courts expect it."""
    if person.last_name and person.first_name:
        parts = [person.last_name, person.first_name, person.middle_name]
        return " ".join(part.strip() for part in parts if part)
    return " ".join((person.full_name or "").split())


def parse_regions(raw: Any) -> List[int]:
    parts = re.split(r"[\s,;]+", str(raw or "").strip())
    if not all(re.fullmatch(r"\d{1,2}", part) and int(part) for part in parts):
        raise ValueError("regions must be region codes, for example: 77, 50")
    return sorted({int(part) for part in parts})


def parse_article(raw: Any) -> Optional[Dict[str, Any]]:
    text = str(raw or "").strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d{3})(?:\.(\d{1,2}))?", text)
    if not match:
        raise ValueError(
            "article must be an article of the Criminal Code: 159 or 159.2"
        )
    return {
        "kind": "criminal",
        "article": int(match[1]),
        "sub_article": int(match[2] or 0),
    }


def _words(name: str) -> List[str]:
    """The surname, the first name and the patronymic; any but the surname may be
    an initial. A former surname in brackets is left out."""
    name = re.sub(r"\([^)]*\)", " ", name.lower().replace("ё", "е"))
    return re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", name)


def _may_be_same(published: List[str], searched: List[str]) -> bool:
    """The surnames are equal and nothing else in the names contradicts."""
    if not published or not searched or published[0] != searched[0]:
        return False
    return all(
        a == b or (1 in (len(a), len(b)) and a[0] == b[0])
        for a, b in zip(published[1:], searched[1:])
    )


def relations(case: Case, searched: str) -> List[str]:
    """How the searched person may be related to the case, by the published roles."""
    name = _words(searched)
    people = [p for p in case.people if _may_be_same(_words(p.name), name)]
    if len(name) > 2:
        # A relative with the same initials must not give a role to the person whose
        # full name is there. Without a patronymic nobody is certain.
        people = [p for p in people if _words(p.name) == name] or people
    found = []
    for person in people:
        role = person.role.lower().replace("ё", "е")
        found.append(next((rel for word, rel in ROLES if word in role), OTHER_ROLE))
    # The name can be hidden by the court or not published at all
    return list(dict.fromkeys(found)) or [OTHER_ROLE]


def to_document(case: Case, searched: str) -> Document:
    fields = {
        "source_url": case.link,
        "created_date": case.entryDate,
        "status": case.status,
        "court": case.court,
        "case_number": case.caseNumber,
        "case_uid": case.cui,
        "instance": case.instance,
        "participants": [
            ", ".join(filter(None, (p.name, p.role, p.articles))) for p in case.people
        ],
        "searched_name": searched,
        "name_match": case.participantMatch,
    }
    return Document(
        title=f"Дело {case.caseNumber or 'без номера'}, {case.court}",
        # A case keeps its UID in every instance, each court gives its own number
        nodeKey=f"sudrf:{case.court}|{case.caseNumber or case.link}",
        doc_type="court_case",
        source="sudrf.ru",
        **{key: value for key, value in fields.items() if value},
    )


@flowsint_enricher
class IndividualToCourtCases(Enricher):
    """[sudrf.ru] Find court cases that mention the name. A match of the name does not prove identity."""

    InputType = Individual
    OutputType = Document

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            sketch_id=sketch_id,
            scan_id=scan_id,
            params_schema=self.get_params_schema(),
            vault=vault,
            params=params,
        )

    @classmethod
    def required_params(cls) -> bool:
        return True

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": "MCP_SUDRF_TOKEN",
                "type": "vaultSecret",
                "description": "Token of the sudrf-mcp server (its MCP_BEARER_TOKEN). Not needed if the installation has one.",
                "required": False,
            },
            {
                "name": "regions",
                "type": "string",
                "description": "Codes of the regions whose courts to search, for example: 77, 50.",
                "required": True,
            },
            {
                "name": "field",
                "type": "select",
                "description": "Kind of cases.",
                "default": "CRIMINAL",
                "options": [{"label": v, "value": k} for k, v in FIELDS.items()],
            },
            {
                "name": "instance",
                "type": "select",
                "description": "Court instance.",
                "default": "FIRST",
                "options": [{"label": v, "value": k} for k, v in INSTANCES.items()],
            },
            {
                "name": "article",
                "type": "string",
                "description": "Article of the Criminal Code, only for criminal cases: 159 or 159.2.",
                "required": False,
            },
            {
                "name": "unverified",
                "type": "select",
                "description": "Add the cases where the court hides the names. It found them by the surname only.",
                "required": False,
                "default": "no",
                "options": [
                    {"label": "Yes", "value": "yes"},
                    {"label": "No", "value": "no"},
                ],
            },
        ]

    @classmethod
    def name(cls) -> str:
        return "individual_to_court_cases"

    @classmethod
    def category(cls) -> str:
        return "Individual"

    @classmethod
    def key(cls) -> str:
        return "full_name"

    def _arguments(self, name: str) -> Dict[str, Any]:
        field = self.params.get("field") or "CRIMINAL"
        article = parse_article(self.params.get("article"))
        if article and field != "CRIMINAL":
            raise ValueError("article can be used only with criminal cases")
        arguments: Dict[str, Any] = {
            "participant_name": name,
            "regions": parse_regions(self.params.get("regions")),
            "field": field,
            "instances": [self.params.get("instance") or "FIRST"],
        }
        if article:
            arguments["article"] = article
        return arguments

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        for person in data:
            name = person_name(person)
            if len(name.split()) < 2:
                raise ValueError("a surname and a first name are needed")
            results.extend(await self._search(person, name))
        return results

    async def _search(self, person: Individual, name: str) -> List[Document]:
        arguments = self._arguments(name)
        token = self.get_secret("MCP_SUDRF_TOKEN", os.getenv("MCP_SUDRF_TOKEN") or None)
        async with McpConnection(SERVER, token=token) as mcp:
            try:
                done: SearchDone = await mcp.call(
                    "search_cases",
                    arguments,
                    SearchDone,
                    timeout=SEARCH_TIMEOUT,
                    on_progress=self._show_progress,
                )
                task_id, stopped = done.taskId, done.blockedReason
            except McpTimeoutError as e:
                if e.task_id is None:
                    raise
                task_id, stopped = e.task_id, "the search took too long"
            except asyncio.CancelledError:
                # The user did not wait for the end
                if mcp.task_id:
                    await self._save_found(mcp, person, name, mcp.task_id)
                raise
            documents = await self._save_found(mcp, person, name, task_id)
            checks: CourtChecks = await mcp.read(
                f"sudrf://search/{task_id}/courts", CourtChecks, timeout=READ_TIMEOUT
            )
        self._report(checks.root, stopped)
        return documents

    async def _save_found(
        self, mcp: McpConnection, person: Individual, name: str, task_id: str
    ) -> List[Document]:
        cases: Cases = await mcp.read(
            f"sudrf://search/{task_id}/results", Cases, timeout=READ_TIMEOUT
        )
        rows = cases.rows
        if self.params.get("unverified") != "yes":
            rows = [case for case in rows if case.participantMatch in NAME_IS_PUBLISHED]
        if skipped := len(cases.rows) - len(rows):
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"[sudrf] {skipped} cases are not added: the courts "
                    "found them by the surname only and do not show the name. The parameter "
                    '"unverified" adds them.'
                },
            )
        return [self._save(person, name, case) for case in rows]

    def _show_progress(self, message: str) -> None:
        Logger.info(self.sketch_id, {"message": f"[sudrf] {message}"})

    def _save(self, person: Individual, name: str, case: Case) -> Document:
        document = to_document(case, name)
        court = Organization(name=case.court)
        self.create_node(person)
        self.create_node(document)
        self.create_node(court)
        for relation in relations(case, name):
            self.create_relationship(person, document, relation)
        self.create_relationship(document, court, "HEARD_IN")
        self.log_graph_message(f"[sudrf] {document.title}")
        return document

    def _report(self, checks: List[CourtCheck], stopped: Optional[str]) -> None:
        """An incomplete search is an error: it must not look like "no cases"."""
        if stopped:
            Logger.error(
                self.sketch_id,
                {"message": f"[sudrf] The search was stopped: {stopped}"},
            )
        failed = [check for check in checks if check.severity != "ok"]
        if failed:
            named = "; ".join(
                f"{c.court}: "
                + (
                    "manual CAPTCHA input is needed"
                    if "CAPTCHA" in c.issue
                    else c.issue
                )
                for c in failed[:MAX_NAMED_COURTS]
            )
            more = len(failed) - MAX_NAMED_COURTS
            Logger.error(
                self.sketch_id,
                {
                    "message": f"[sudrf] The result is incomplete, {len(failed)} of "
                    f"{len(checks)} courts gave no full answer. {named}"
                    + (f"; and {more} more" if more > 0 else "")
                },
            )


# Make types available at module level for easy access
InputType = IndividualToCourtCases.InputType
OutputType = IndividualToCourtCases.OutputType
