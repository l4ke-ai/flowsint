from typing import Any, List, Optional, Set
from urllib.parse import urlparse

from reconspread import Crawler

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.url_safety import safe_get, validate_url_safe
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.domain import Domain
from flowsint_types.website import Website


class SameSiteCrawler(Crawler):
    """Crawler opens every link it finds. Links of another site are not links of
    this one, so only pages of the starting site are opened."""

    def _extract_urls(self, soup: Any, base_url: str) -> Set[str]:
        return {
            url
            for url in super()._extract_urls(soup, base_url)
            if self._is_same_domain(url, self.final_url)
        }


@flowsint_enricher
class WebsiteToLinks(Enricher):
    """From website to spread crawler that extracts domains and internal/external links."""

    # Define types as class attributes - base class handles schema generation automatically
    InputType = Website
    OutputType = Website

    @classmethod
    def name(cls) -> str:
        return "website_to_links"

    @classmethod
    def category(cls) -> str:
        return "Website"

    @classmethod
    def key(cls) -> str:
        return "url"

    def extract_domain(self, url: str) -> str:
        """Extract the host from a URL."""
        try:
            return urlparse(url).hostname or ""
        except ValueError:
            return ""

    def _to_domain(self, host: str) -> Optional[Domain]:
        """None for hosts that are not domains, such as IP addresses."""
        try:
            return Domain(domain=host)
        except ValueError:
            return None

    def _create_website(self, website: Website, domain: Optional[Domain]) -> None:
        """Create the website node and link it to its domain."""
        self.create_node(website)
        if domain:
            self.create_node(domain)
            self.create_relationship(website, domain, "BELONGS_TO_DOMAIN")
            self.log_graph_message(
                f"Website {website.url} belongs to domain {domain.domain}"
            )

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        """Crawl websites using reconspread to extract internal and external links."""
        results = []

        for website in data:
            try:
                # Validates the starting URL.
                validate_url_safe(str(website.url))
                Logger.info(
                    self.sketch_id,
                    {"message": f"Starting reconspread crawl of {str(website.url)}"},
                )

                # Extract main domain from input website (needed in callback)
                main_domain = self.extract_domain(str(website.url))
                main_domain_obj = self._to_domain(main_domain)

                # Create main website and domain nodes upfront
                if self._graph_service:
                    self._create_website(website, main_domain_obj)

                # Store discovered URLs
                internal_urls = []
                external_urls = []
                external_domains = set()

                def url_handler(url: str, is_external: bool = False) -> None:
                    """Custom callback to handle URLs as they're discovered."""
                    try:
                        url_obj = Website(url=url)
                    except ValueError:
                        Logger.warn(
                            self.sketch_id, {"message": f"Skipping invalid link: {url}"}
                        )
                        return

                    host = self.extract_domain(url)
                    # After a redirect the crawler knows only the new host, the
                    # original one is still this site.
                    is_external = is_external and host != main_domain
                    domain_obj = self._to_domain(host)
                    if not is_external:
                        internal_urls.append(url)
                        Logger.info(
                            self.sketch_id, {"message": f"[INTERNAL] Found: {url}"}
                        )
                        # Don't create duplicate of main website
                        if url == str(website.url):
                            return
                    else:
                        external_urls.append(url)
                        if domain_obj:
                            external_domains.add(host)
                        Logger.info(
                            self.sketch_id,
                            {"message": f"[EXTERNAL] Found: {url} -> Domain: {host}"},
                        )

                    if not self._graph_service:
                        return
                    self._create_website(url_obj, domain_obj)
                    self.create_relationship(website, url_obj, "LINKS_TO")
                    self.log_graph_message(f"Website {website.url} links to {url}")
                    if is_external and main_domain_obj and domain_obj:
                        self.create_relationship(
                            main_domain_obj, domain_obj, "LINKS_TO"
                        )

                # Create crawler with custom callback
                crawler = SameSiteCrawler(
                    url=str(website.url),
                    recursive=True,
                    same_domain_only=False,
                    verbose=False,  # Disable default verbose output
                    _on_result_callback=url_handler,  # Use our custom handler
                )

                # Perform the crawl
                crawler.fetch()
                crawler.extract_urls()

                if not internal_urls and not external_urls:
                    # The crawler hides errors: find out if the site is available
                    safe_get(str(website.url), timeout=10).raise_for_status()

                website_result = {
                    "website": str(website.url),
                    "main_domain": main_domain,
                    "internal_urls": internal_urls,
                    "external_urls": external_urls,
                    "external_domains": list(external_domains),
                }

                # Log results
                Logger.info(
                    self.sketch_id,
                    {
                        "message": f"Spread crawl completed for {str(website.url)}: "
                        f"Main domain: {main_domain}, "
                        f"{len(internal_urls)} internal URLs, "
                        f"{len(external_urls)} external URLs, "
                        f"{len(external_domains)} external domains found."
                    },
                )

                results.append(website_result)

            except Exception as e:
                # Log error but continue with other websites
                Logger.error(
                    self.sketch_id,
                    {"message": f"Error crawling {str(website.url)}: {str(e)}"},
                )

                # Still create main website and domain nodes even on error
                main_domain = self.extract_domain(str(website.url))
                if self._graph_service:
                    self._create_website(website, self._to_domain(main_domain))

                # Add empty result for failed website
                results.append(
                    {
                        "website": str(website.url),
                        "main_domain": main_domain,
                        "internal_urls": [],
                        "external_urls": [],
                        "external_domains": [],
                    }
                )
                continue

        return results

    def postprocess(
        self, results: List[OutputType], original_input: List[InputType]
    ) -> List[OutputType]:
        # Neo4j nodes and relationships are created in real-time during the callback
        # No additional processing needed here
        return results


InputType = WebsiteToLinks.InputType
OutputType = WebsiteToLinks.OutputType
