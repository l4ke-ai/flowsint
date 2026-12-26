"""Company or sole trader from EGRUL/EGRIP by its registration or tax number.

The data comes from a self-hosted mcp-egrul server with an extract of the
Federal Tax Service, see docs/egrul-enricher.md.
"""

import re
from datetime import date
from typing import Any, Dict, List, Optional, Self

from pydantic import BaseModel, model_validator

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.mcp_client import McpConnection
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.identifier import Identifier
from flowsint_types.organization import Organization

SERVER = "egrul"
TIMEOUT = 30
# The tax service updates the extract daily; the operator imports it by hand.
STALE_AFTER_DAYS = 90
SCHEMES = {"inn", "ogrn", "ogrnip", "other", ""}
TOOLS = {
    10: ("search_by_inn", "inn", "companies"),
    12: ("search_by_inn", "inn", "individual_entrepreneurs"),
    13: ("search_by_ogrn", "ogrn", "companies"),
    15: ("search_by_ogrn", "ogrn", "individual_entrepreneurs"),
}


class EgrulError(Exception):
    """The registry gave no usable answer."""


class Okved(BaseModel):
    code: str
    description: Optional[str] = None


class Card(BaseModel):
    """CompanyCard or IECard of mcp-egrul, or its error, sent as a normal answer."""

    error: bool = False
    code: Optional[str] = None

    inn: str = ""
    ogrn: str = ""
    ogrnip: str = ""
    kpp: Optional[str] = None
    name_short: str = ""
    name_full: Optional[str] = None
    fio: str = ""
    status: Optional[str] = None
    registered_at: Optional[date] = None
    liquidated_at: Optional[date] = None
    closed_at: Optional[date] = None
    address_legal: Optional[str] = None
    okved_main: Optional[Okved] = None
    authorized_capital: Optional[float] = None
    source: Optional[str] = None
    source_date: Optional[date] = None
    fetched_at: Optional[str] = None

    @model_validator(mode="after")
    def is_complete(self) -> Self:
        company = self.ogrn and self.name_short
        trader = self.ogrnip and self.fio
        if not self.error and not (
            self.inn and self.source_date and (company or trader)
        ):
            raise ValueError("neither a card nor an error")
        return self


class Ping(BaseModel):
    hosted_mode: bool = False
    counts: Dict[str, int] = {}


def to_organization(card: Card) -> Organization:
    closed = card.liquidated_at or card.closed_at
    okved = card.okved_main
    fields: Dict[str, Any] = {
        "inn": card.inn,
        "ogrn": card.ogrn or card.ogrnip,
        "kpp": card.kpp,
        "full_name": card.name_full,
        "status": card.status,
        "registered_at": card.registered_at and card.registered_at.isoformat(),
        "closed_at": closed and closed.isoformat(),
        "legal_address": card.address_legal,
        "main_activity": okved and f"{okved.code} {okved.description or ''}".strip(),
        "authorized_capital": card.authorized_capital,
        "registry": "ЕГРИП" if card.ogrnip else "ЕГРЮЛ",
        "data_source": card.source,
        "source_date": card.source_date and card.source_date.isoformat(),
        "fetched_at": card.fetched_at,
    }
    return Organization(
        name=f"ИП {card.fio}" if card.ogrnip else card.name_short,
        **{key: value for key, value in fields.items() if value is not None},
    )


@flowsint_enricher
class IdentifierToEgrul(Enricher):
    """[EGRUL] Find a Russian company or sole trader by its INN, OGRN or OGRNIP."""

    InputType = Identifier
    OutputType = Organization

    @classmethod
    def name(cls) -> str:
        return "identifier_to_egrul"

    @classmethod
    def category(cls) -> str:
        return "Identifier"

    @classmethod
    def key(cls) -> str:
        return "value"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        for identifier in data:
            card = await self._find(identifier)
            if card is None:
                Logger.info(
                    self.sketch_id,
                    {"message": f"[EGRUL] {identifier.nodeLabel}: not in the extract."},
                )
                continue
            organization = to_organization(card)
            self._save(identifier, card, organization)
            results.append(organization)
        return results

    async def _find(self, identifier: Identifier) -> Optional[Card]:
        value = re.sub(r"[\s-]", "", identifier.value)
        scheme = (identifier.scheme or "").lower()
        if scheme not in SCHEMES or not value.isdecimal() or len(value) not in TOOLS:
            raise EgrulError(
                "only INN (10 or 12 digits), OGRN (13) and OGRNIP (15) are supported"
            )
        tool, argument, table = TOOLS[len(value)]
        async with McpConnection(SERVER) as mcp:
            card: Card = await mcp.call(tool, {argument: value}, Card, timeout=TIMEOUT)
            if not card.error:
                return card
            if card.code != "not_found":
                raise EgrulError(f"the registry server answered: {card.code}")
            state: Ping = await mcp.call("ping", {}, Ping, timeout=TIMEOUT)
        if not state.hosted_mode and not state.counts.get(table):
            raise EgrulError(
                "the registry server has no data: import the extract of the tax service"
            )
        return None

    def _save(
        self, identifier: Identifier, card: Card, organization: Organization
    ) -> None:
        self.create_node(organization)
        numbers = [identifier]
        known = re.sub(r"[\s-]", "", identifier.value)
        for scheme, value in (("inn", card.inn), ("ogrn", card.ogrn or card.ogrnip)):
            if value != known:
                numbers.append(Identifier(value=value, scheme=scheme, country="RU"))
        for number in numbers:
            self.create_node(number)
            self.create_relationship(
                organization, number, "ORGANIZATION_HAS_IDENTIFIER"
            )
        self.log_graph_message(
            f"{identifier.nodeLabel} -> {organization.name}, data as of {card.source_date}"
        )
        if (
            card.source_date
            and (date.today() - card.source_date).days > STALE_AFTER_DAYS
        ):
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"[EGRUL] The extract is old: data as of {card.source_date}."
                },
            )


# Make types available at module level for easy access
InputType = IdentifierToEgrul.InputType
OutputType = IdentifierToEgrul.OutputType
