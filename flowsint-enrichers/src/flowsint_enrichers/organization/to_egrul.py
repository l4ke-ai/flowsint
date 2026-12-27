"""Company of the graph in EGRUL: its card by the number, candidates by the name.

A name does not tell which of the namesakes is meant. They become separate nodes,
and the enricher started on the right one adds its card.
"""

import re
from typing import List, Optional

from pydantic import BaseModel

from flowsint_core.core.logger import Logger
from flowsint_core.core.mcp_client import McpConnection
from flowsint_enrichers.identifier.to_egrul import (
    SERVER,
    TIMEOUT,
    TOOLS,
    EgrulEnricher,
    EgrulError,
    digits,
    to_organization,
)
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.organization import Organization

MAX_CANDIDATES = 20


class Hit(BaseModel):
    inn: str
    ogrn: str
    name: str
    status: Optional[str] = None
    address_legal: Optional[str] = None


class Hits(BaseModel):
    """Answer of search_by_name, or an error, sent as a normal answer."""

    error: bool = False
    code: Optional[str] = None
    hits: List[Hit] = []


def to_candidate(hit: Hit) -> Organization:
    fields = {"status": hit.status, "legal_address": hit.address_legal}
    candidate = Organization(
        name=hit.name,
        inn=hit.inn,
        ogrn=hit.ogrn,
        registry="ЕГРЮЛ",
        **{key: value for key, value in fields.items() if value},
    )
    # Namesakes would look the same on the graph
    candidate.nodeLabel = f"{hit.name}, ИНН {hit.inn}"
    return candidate


def registry_number(organization: Organization) -> str:
    for field in ("ogrn", "inn"):
        number = digits(getattr(organization, field, None))
        if number:
            if not number.isdecimal() or len(number) not in TOOLS:
                raise EgrulError(f"the organization has a wrong {field.upper()}")
            return number
    return ""


@flowsint_enricher
class OrganizationToEgrul(EgrulEnricher):
    """[EGRUL] Card of a Russian company by its number. Without a number, finds companies with such a name to choose from."""

    InputType = Organization
    OutputType = Organization

    @classmethod
    def name(cls) -> str:
        return "organization_to_egrul"

    @classmethod
    def category(cls) -> str:
        return "Organization"

    @classmethod
    def key(cls) -> str:
        return "name"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        for organization in data:
            number = registry_number(organization)
            if number:
                results += await self._card(organization, number)
            else:
                results += await self._candidates(organization)
        return results

    async def _card(self, organization: Organization, number: str) -> List[OutputType]:
        card = await self._find(number)
        if card is None:
            self._not_found(organization)
            return []
        found = to_organization(card)
        # The same node, also if it was known only by its INN
        found.nodeKey = organization.nodeKey
        found.nodeLabel = organization.nodeLabel
        self._save(card, found)
        return [found]

    async def _candidates(self, organization: Organization) -> List[OutputType]:
        # The server drops punctuation and would search "A-B" as one word
        query = " ".join(re.findall(r"\w+", str(organization.name)))
        async with McpConnection(SERVER) as mcp:
            answer: Hits = await mcp.call(
                "search_by_name",
                {"query": query, "limit": MAX_CANDIDATES},
                Hits,
                timeout=TIMEOUT,
            )
            if answer.error:
                raise EgrulError(f"the registry server answered: {answer.code}")
            if not answer.hits:
                await self._check_data(mcp, "companies")
                self._not_found(organization)
                return []
        candidates = [to_candidate(hit) for hit in answer.hits]
        for hit, candidate in zip(answer.hits, candidates):
            self.create_node(candidate)
            self.create_relationship(organization, candidate, "POSSIBLE_MATCH")
            details = (candidate.nodeLabel, hit.status, hit.address_legal)
            self.log_graph_message(", ".join(filter(None, details)))
        self.log_graph_message(
            f"{organization.nodeLabel}: companies with such a name: {len(candidates)}. "
            "Start the enricher on the right one to get its card."
        )
        if len(candidates) == MAX_CANDIDATES:
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"[EGRUL] Only the first {MAX_CANDIDATES} companies are "
                    "shown, make the name more exact."
                },
            )
        return candidates

    def _not_found(self, organization: Organization) -> None:
        Logger.info(
            self.sketch_id,
            {"message": f"[EGRUL] {organization.nodeLabel}: not in the extract."},
        )


# Make types available at module level for easy access
InputType = OrganizationToEgrul.InputType
OutputType = OrganizationToEgrul.OutputType
