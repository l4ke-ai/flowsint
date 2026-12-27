"""Records of OpenSanctions that may be about the company."""

from typing import List

from flowsint_enrichers.opensanctions import OpenSanctionsEnricher
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.organization import Organization
from flowsint_types.source_record import SourceRecord


@flowsint_enricher
class OrganizationToOpenSanctions(OpenSanctionsEnricher):
    """[OpenSanctions] Records about sanctions that may be about the company."""

    InputType = Organization
    OutputType = SourceRecord

    @classmethod
    def name(cls) -> str:
        return "organization_to_opensanctions"

    @classmethod
    def category(cls) -> str:
        return "Organization"

    @classmethod
    def key(cls) -> str:
        return "name"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        for company in data:
            properties = {
                "name": [company.name],
                "innCode": [getattr(company, "inn", None)],
                "ogrnCode": [getattr(company, "ogrn", None)],
            }
            results += await self._find(company, "Company", properties)
        return results


# Make types available at module level for easy access
InputType = OrganizationToOpenSanctions.InputType
OutputType = OrganizationToOpenSanctions.OutputType
