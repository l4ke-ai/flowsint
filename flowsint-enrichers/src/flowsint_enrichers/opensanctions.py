"""What the enrichers of people and companies have in common about OpenSanctions.

A yente server compares a person or a company with the records of its datasets:
sanctions, public officials and others. See docs/opensanctions-enricher.md.
"""

import asyncio
import os
import re
from typing import Any, Dict, List, Optional

import requests
from pydantic import BaseModel, Field

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_types.flowsint_base import FlowsintType
from flowsint_types.source_record import SourceRecord

PUBLIC_API = "https://api.opensanctions.org"
TIMEOUT = 60
MAX_CANDIDATES = 10

# Kinds of records. A sanction and a public office are different things
CATEGORIES = {
    "sanction": "Санкции",
    "sanction.linked": "Связь с лицом под санкциями",
    "sanction.counter": "Контрсанкции",
    "role.pep": "Публичное должностное лицо",
    "role.rca": "Близкий публичного должностного лица",
    "debarment": "Отстранение от закупок",
    "wanted": "Розыск",
    "crime": "Сообщения о преступлениях",
}
# What yente reports as the reasons of a match
REASONS = {
    "name_match": "имя",
    "inn_code_match": "ИНН",
    "ogrn_code_match": "ОГРН",
}
FIELDS = {
    "name": "Имена",
    "alias": "Другие имена",
    "birthDate": "Дата рождения",
    "innCode": "ИНН",
    "ogrnCode": "ОГРН",
    "country": "Страна",
    "position": "Должность",
    "program": "Программа",
    "notes": "Примечание",
}


class Reason(BaseModel):
    score: Optional[float] = 0


class Candidate(BaseModel):
    id: str
    caption: str
    properties: Dict[str, List[Any]] = {}
    datasets: List[str] = []
    first_seen: Optional[str] = None
    last_change: Optional[str] = None
    score: float
    explanations: Dict[str, Reason] = {}


class Query(BaseModel):
    properties: Dict[str, Any] = {}


class Total(BaseModel):
    value: int


class Answer(BaseModel):
    status: int
    results: List[Candidate]
    total: Total
    query: Query = Field(default_factory=Query)


class Answers(BaseModel):
    responses: Dict[str, Answer]


def iso_date(text: Optional[str]) -> Optional[str]:
    """02.01.1970 as 1970-01-02: the server ignores a date written otherwise."""
    text = (text or "").strip()
    found = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", text)
    return "-".join(reversed(found.groups())) if found else text or None


def reasons(sent: Dict[str, List[str]], candidate: Candidate) -> List[str]:
    """What is the same in the query and in the record."""
    found = [
        text
        for name, text in REASONS.items()
        if (reason := candidate.explanations.get(name)) and reason.score
    ]
    for mine in sent.get("birthDate", []):
        for other in map(str, candidate.properties.get("birthDate", [])):
            # A record may know only the year
            if mine.startswith(other) or other.startswith(mine):
                whole = min(len(mine), len(other)) == len("1970-01-02")
                found.append("дата рождения" if whole else "год рождения")
    return list(dict.fromkeys(found))


def to_record(sent: Dict[str, List[str]], candidate: Candidate) -> SourceRecord:
    properties = candidate.properties
    topics = [str(topic) for topic in properties.get("topics", [])]
    matched = reasons(sent, candidate)
    return SourceRecord(
        record_key=f"opensanctions:{candidate.id}",
        record_id=candidate.id,
        source_name=", ".join(candidate.datasets),
        source_heading=candidate.caption,
        fields=[
            f"{title}: {', '.join(map(str, properties[name]))}"
            for name, title in FIELDS.items()
            if properties.get(name)
        ],
        name_match_only=matched == ["имя"],
        category=[CATEGORIES.get(topic, topic) for topic in topics],  # type: ignore[call-arg]
        matched_by=matched,
        # How similar the server finds them, not how probable it is
        match_score=round(candidate.score, 2),
        source_urls=properties.get("sourceUrl"),
        first_seen=candidate.first_seen,
        last_change=candidate.last_change,
    )


class OpenSanctionsEnricher(Enricher):
    """Looks for records about the input. A record is never merged with it."""

    OutputType = SourceRecord

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(params_schema=self.get_params_schema(), **kwargs)

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": "OPENSANCTIONS_API_KEY",
                "type": "vaultSecret",
                "description": "Key of api.opensanctions.org. Not needed for your own yente server.",
                "required": False,
            },
            {
                "name": "dataset",
                "type": "string",
                "description": "Where to look: default, sanctions, peps or another dataset of the server.",
                "required": False,
                "default": "default",
            },
        ]

    async def _find(
        self, item: FlowsintType, schema: str, properties: Dict[str, List[Any]]
    ) -> List[SourceRecord]:
        sent = {
            name: texts
            for name, values in properties.items()
            if (texts := [str(v).strip() for v in values if v and str(v).strip()])
        }
        if not sent:
            raise ValueError("a name or a number is needed")
        # In a thread, so that the scan can be stopped meanwhile
        answer = await asyncio.to_thread(self._ask, schema, sent)
        self._warn_about_ignored(sent, answer)
        records = [to_record(sent, candidate) for candidate in answer.results]
        for record in records:
            self.create_node(item)
            self.create_node(record)
            self.create_relationship(item, record, "POSSIBLE_MATCH")
        self.log_graph_message(
            f"[OpenSanctions] {len(records)} possible matches. Compare them yourself: "
            "a match does not prove that it is the same person or company."
        )
        if answer.total.value > len(records):
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"[OpenSanctions] {answer.total.value} matches, only the first {len(records)} are added."
                },
            )
        return records

    def _ask(self, schema: str, properties: Dict[str, List[str]]) -> Answer:
        url = os.getenv("YENTE_URL", "").strip().rstrip("/")
        key = self.get_secret("OPENSANCTIONS_API_KEY")
        if not url:
            if not key:
                raise ValueError(
                    "set YENTE_URL to your yente server or add a key of api.opensanctions.org"
                )
            url = PUBLIC_API
        dataset = str(self.params.get("dataset") or "default").strip()
        if not re.fullmatch(r"\w+", dataset):
            raise ValueError("dataset must be a name such as default or sanctions")
        response = requests.post(
            f"{url}/match/{dataset}",
            params={"limit": str(MAX_CANDIDATES)},
            json={"queries": {"q": {"schema": schema, "properties": properties}}},
            # The key is only for the public service
            headers={"Authorization": f"ApiKey {key}"}
            if key and url == PUBLIC_API
            else {},
            timeout=TIMEOUT,
            allow_redirects=False,
        )
        if response.status_code == 404:
            raise ValueError(f"the server has no dataset '{dataset}'")
        if response.status_code in (401, 403):
            raise PermissionError("the server refused the key")
        if response.status_code != 200:
            raise RuntimeError(f"the server answered HTTP {response.status_code}")
        answer = Answers.model_validate(response.json()).responses["q"]
        if answer.status != 200:
            raise RuntimeError(f"the server could not compare: {answer.status}")
        return answer

    def _warn_about_ignored(self, sent: Dict[str, List[str]], answer: Answer) -> None:
        """The server silently drops a number with a wrong check digit."""
        ignored = [
            FIELDS[name] for name in sent if not answer.query.properties.get(name)
        ]
        if ignored:
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"[OpenSanctions] Not used, the value looks wrong: {', '.join(ignored)}."
                },
            )
