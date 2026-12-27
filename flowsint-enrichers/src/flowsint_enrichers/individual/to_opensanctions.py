"""Records of OpenSanctions that may be about the person."""

from typing import List

from flowsint_enrichers.individual.to_court_cases import person_name
from flowsint_enrichers.opensanctions import OpenSanctionsEnricher, iso_date
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.individual import Individual
from flowsint_types.source_record import SourceRecord


@flowsint_enricher
class IndividualToOpenSanctions(OpenSanctionsEnricher):
    """[OpenSanctions] Records about sanctions and public offices that may be about the person."""

    InputType = Individual
    OutputType = SourceRecord

    @classmethod
    def name(cls) -> str:
        return "individual_to_opensanctions"

    @classmethod
    def category(cls) -> str:
        return "Individual"

    @classmethod
    def key(cls) -> str:
        return "full_name"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        for person in data:
            properties = {
                "name": [person_name(person)],
                "alias": person.aliases or [],
                "birthDate": [iso_date(person.birth_date)],
                "innCode": [getattr(person, "inn", None) or person.tax_id],
            }
            results += await self._find(person, "Person", properties)
        return results


# Make types available at module level for easy access
InputType = IndividualToOpenSanctions.InputType
OutputType = IndividualToOpenSanctions.OutputType
