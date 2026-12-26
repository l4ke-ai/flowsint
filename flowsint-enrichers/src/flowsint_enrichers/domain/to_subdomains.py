from typing import Any, Dict, List, Optional

import requests
from tools.network.subfinder import SubfinderTool

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.utils import is_valid_domain
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.domain import Domain

# How many names the final message shows
EXAMPLES = 5


@flowsint_enricher
class SubdomainEnricher(Enricher):
    """Enricher to find subdomains associated with a domain."""

    # Define types as class attributes - base class handles schema generation automatically
    InputType = Domain
    OutputType = Domain

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        **kwargs: Any,
    ):
        super().__init__(
            sketch_id=sketch_id,
            scan_id=scan_id,
            params_schema=self.get_params_schema(),
            **kwargs,
        )

    @classmethod
    def name(cls) -> str:
        return "domain_to_subdomains"

    @classmethod
    def category(cls) -> str:
        return "Domain"

    @classmethod
    def key(cls) -> str:
        return "domain"

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        """Declare parameters for this enricher."""
        return [
            {
                "name": "max_subdomains",
                "type": "select",
                "description": "How many subdomains of each domain to add. "
                "Names closest to the domain come first.",
                "required": False,
                "default": "2000",
                "options": [
                    {"label": "500", "value": "500"},
                    {"label": "2000", "value": "2000"},
                    {"label": "10000", "value": "10000"},
                    {"label": "All", "value": "all"},
                ],
            }
        ]

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        """Find subdomains using subfinder (Docker) or fallback to crt.sh."""
        domains: List[OutputType] = []

        for md in data:
            d = Domain(domain=md.domain)
            # Try subfinder first (Docker-based)
            subdomains = self.__get_subdomains_from_subfinder(d.domain)

            # If subfinder fails or returns no results, fallback to crt.sh
            if not subdomains:
                Logger.info(
                    self.sketch_id,
                    {
                        "message": f"No subdomains from subfinder for {d.domain}, trying crt.sh"
                    },
                )
                subdomains = self.__get_subdomains_from_crtsh(d.domain)

            domains.append({"domain": d.domain, "subdomains": sorted(subdomains)})

        return domains

    def __get_subdomains_from_crtsh(self, domain: str) -> set[str]:
        subdomains: set[str] = set()
        try:
            response = requests.get(
                f"https://crt.sh/?q=%25.{domain}&output=json", timeout=60
            )
            response.raise_for_status()
            entries = response.json()
            for entry in entries:
                name_value = entry.get("name_value", "")
                for sub in name_value.split("\n"):
                    sub = sub.strip().lower()
                    if (
                        "*" not in sub
                        and is_valid_domain(sub)
                        and sub.endswith(f".{domain}")
                    ):
                        subdomains.add(sub)
                    elif "*" in sub:
                        continue
        except Exception as e:
            Logger.error(
                self.sketch_id, {"message": f"crt.sh failed for {domain}: {e}"}
            )
        return subdomains

    def __get_subdomains_from_subfinder(self, domain: str) -> set[str]:
        subdomains: set[str] = set()
        try:
            subfinder = SubfinderTool()
            subdomains = subfinder.launch(domain)
        except Exception as e:
            Logger.error(
                self.sketch_id, {"message": f"subfinder exception for {domain}: {e}"}
            )
        return subdomains

    def postprocess(
        self, results: List[Any], original_input: List[InputType]
    ) -> List[OutputType]:
        output: List[OutputType] = []
        limit = self.params.get("max_subdomains") or "2000"
        for domain_obj in results:
            if not self._graph_service:
                continue
            found = sorted(
                domain_obj["subdomains"], key=lambda name: (name.count("."), name)
            )
            kept = found if limit == "all" else found[: int(limit)]
            parent_domain_obj = Domain(domain=domain_obj["domain"])
            for subdomain in kept:
                subdomain_obj = Domain(domain=subdomain)
                output.append(subdomain_obj)
                self.create_node(subdomain_obj)
                self.create_relationship(
                    parent_domain_obj, subdomain_obj, "HAS_SUBDOMAIN"
                )

            # One message, a line for each of thousands of names slows the scan
            examples = ", ".join(kept[:EXAMPLES]) + (
                ", ..." if len(kept) > EXAMPLES else ""
            )
            self.log_graph_message(
                f"{domain_obj['domain']} -> {len(found)} subdomain(s) found"
                + (f": {examples}" if kept else ".")
            )
            if len(kept) < len(found):
                Logger.warn(
                    self.sketch_id,
                    {
                        "message": f"Only {len(kept)} of {len(found)} subdomains of "
                        f"{domain_obj['domain']} were added. Raise max_subdomains "
                        "to add more."
                    },
                )

        return output


InputType = SubdomainEnricher.InputType
OutputType = SubdomainEnricher.OutputType
