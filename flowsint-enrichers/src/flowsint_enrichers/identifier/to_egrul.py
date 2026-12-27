"""Company or sole trader from EGRUL/EGRIP by its registration or tax number.

The data comes from a self-hosted mcp-egrul server with an extract of the
Federal Tax Service, see docs/egrul-enricher.md.
"""

import re
from datetime import date
from typing import Any, Dict, List, Literal, Optional, Self, Union

from pydantic import BaseModel, model_validator

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.mcp_client import McpConnection
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.identifier import Identifier
from flowsint_types.individual import Individual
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


class Director(BaseModel):
    fio: str
    position: Optional[str] = None
    inn: Optional[str] = None


class Founder(BaseModel):
    type: Literal["person", "legal"]
    name: str
    inn: Optional[str] = None
    # The server also sends 0 when the extract gives no share
    share_percent: float = 0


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
    director: Optional[Director] = None
    founders: List[Founder] = []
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


def digits(value: Any) -> str:
    return re.sub(r"[\s-]", "", str(value or ""))


def founder_text(founder: Founder) -> str:
    share = f", {founder.share_percent:g}%" if founder.share_percent else ""
    return f"{founder.name}{share}"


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
        "director": card.director
        and ", ".join(filter(None, (card.director.fio, card.director.position))),
        "founders": [founder_text(founder) for founder in card.founders] or None,
        "registry": "ЕГРИП" if card.ogrnip else "ЕГРЮЛ",
        "data_source": card.source,
        "source_date": card.source_date and card.source_date.isoformat(),
        "fetched_at": card.fetched_at,
    }
    return Organization(
        name=f"ИП {card.fio}" if card.ogrnip else card.name_short,
        **{key: value for key, value in fields.items() if value is not None},
    )


class EgrulEnricher(Enricher):
    """What the enrichers of the registry have in common."""

    async def _find(self, number: str) -> Optional[Card]:
        tool, argument, table = TOOLS[len(number)]
        async with McpConnection(SERVER) as mcp:
            card: Card = await mcp.call(tool, {argument: number}, Card, timeout=TIMEOUT)
            if not card.error:
                return card
            if card.code != "not_found":
                raise EgrulError(f"the registry server answered: {card.code}")
            await self._check_data(mcp, table)
        return None

    async def _check_data(self, mcp: McpConnection, table: str) -> None:
        """Nothing is found in a registry without data too, and that is a failure."""
        state: Ping = await mcp.call("ping", {}, Ping, timeout=TIMEOUT)
        if not state.hosted_mode and not state.counts.get(table):
            raise EgrulError(
                "the registry server has no data: import the extract of the tax service"
            )

    def _save(
        self, card: Card, organization: Organization, known: Optional[Identifier] = None
    ) -> None:
        """`known` is the number searched for, it is already in the graph."""
        self.create_node(organization)
        numbers = [known] if known else []
        for scheme, value in (("inn", card.inn), ("ogrn", card.ogrn or card.ogrnip)):
            if not known or value != digits(known.value):
                numbers.append(Identifier(value=value, scheme=scheme, country="RU"))
        for number in numbers:
            self.create_node(number)
            self.create_relationship(
                organization, number, "ORGANIZATION_HAS_IDENTIFIER"
            )
        if card.director:
            self._save_person(
                card, organization, "HAS_LEADER", card.director.fio, card.director.inn
            )
        for founder in card.founders:
            if founder.type == "person":
                self._save_person(
                    card, organization, "HAS_FOUNDER", founder.name, founder.inn
                )
            else:
                self._save_company(card, organization, founder)
        self.log_graph_message(
            f"{organization.name}: data as of {card.source_date}, "
            f"founders: {len(card.founders)}"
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

    def _save_person(
        self,
        card: Card,
        organization: Organization,
        relation: str,
        name: str,
        inn: Optional[str],
    ) -> None:
        person = Individual(
            full_name=name,
            tax_id=inn,
            source=organization.registry,
            # A name does not identify a person: without a number it is a separate
            # node for each company and role
            nodeKey=f"inn:{inn}" if inn else f"{name}|{relation}|ogrn:{card.ogrn}",
        )
        self._link(organization, relation, person, inn, "HAS_IDENTIFIER")

    def _save_company(
        self, card: Card, organization: Organization, founder: Founder
    ) -> None:
        fields = {"inn": founder.inn} if founder.inn else {}
        company = Organization(
            name=founder.name,
            nodeKey=f"inn:{founder.inn}"
            if founder.inn
            else f"{founder.name}|HAS_FOUNDER|ogrn:{card.ogrn}",
            **fields,
        )
        self._link(
            organization,
            "HAS_FOUNDER",
            company,
            founder.inn,
            "ORGANIZATION_HAS_IDENTIFIER",
        )

    def _link(
        self,
        organization: Organization,
        relation: str,
        node: Union[Individual, Organization],
        inn: Optional[str],
        has_identifier: str,
    ) -> None:
        self.create_node(node)
        self.create_relationship(organization, node, relation)
        if inn:
            number = Identifier(value=inn, scheme="inn", country="RU")
            self.create_node(number)
            self.create_relationship(node, number, has_identifier)


@flowsint_enricher
class IdentifierToEgrul(EgrulEnricher):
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
            number = digits(identifier.value)
            scheme = (identifier.scheme or "").lower()
            if (
                scheme not in SCHEMES
                or not number.isdecimal()
                or len(number) not in TOOLS
            ):
                raise EgrulError(
                    "only INN (10 or 12 digits), OGRN (13) and OGRNIP (15) are supported"
                )
            card = await self._find(number)
            if card is None:
                Logger.info(
                    self.sketch_id,
                    {"message": f"[EGRUL] {identifier.nodeLabel}: not in the extract."},
                )
                continue
            organization = to_organization(card)
            self._save(card, organization, identifier)
            results.append(organization)
        return results


# Make types available at module level for easy access
InputType = IdentifierToEgrul.InputType
OutputType = IdentifierToEgrul.OutputType
