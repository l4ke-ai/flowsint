"""Archived copies of a page in the Wayback Machine, from its CDX index.

See docs/web-archive-enricher.md.
"""

import asyncio
from datetime import datetime
from typing import Any, Dict, List
from urllib.parse import urlsplit, urlunsplit

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.url_safety import safe_get
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.document import Document
from flowsint_types.website import Website

CDX_URL = "https://web.archive.org/cdx/search/cdx"
FIELDS = ["timestamp", "original", "mimetype", "digest"]
# The index sometimes needs half a minute for a page with many copies
TIMEOUT = 90
DEFAULT_SNAPSHOTS = 10
MAX_SNAPSHOTS = 100


def parse_date(name: str, value: Any) -> str:
    """2020, 2020-05 or 2020-05-17 as the archive wants it: 2020, 202005, 20200517.

    The archive answers a wrong date with "no copies", so it is checked here.
    """
    text = str(value or "").strip()
    for form in ("%Y", "%Y-%m", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, form).strftime(form.replace("-", ""))
        except ValueError:
            continue
    if text:
        raise ValueError(f"{name} must look like 2020, 2020-05 or 2020-05-17")
    return ""


def without_login(url: str) -> str:
    """The address without user:password@, which the archive keeps in some copies."""
    parts = urlsplit(url)
    return urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))


def to_document(timestamp: str, original: str, mimetype: str, digest: str) -> Document:
    taken = datetime.strptime(timestamp, "%Y%m%d%H%M%S")
    page = without_login(original)
    return Document(
        title=f"Снимок {taken:%Y-%m-%d %H:%M}, {page}",
        nodeKey=f"wayback:{timestamp}/{page}",
        doc_type="archived_page",
        created_date=f"{taken:%Y-%m-%dT%H:%M:%SZ}",
        source_url=f"https://web.archive.org/web/{timestamp}/{page}",
        source="web.archive.org",  # type: ignore[call-arg]  # extra fields
        original_url=page,
        mime_type=mimetype,
        digest=digest,
    )


@flowsint_enricher
class WebsiteToArchive(Enricher):
    """[Wayback Machine] Finds archived copies of a page: links and dates, without downloading them."""

    InputType = Website
    OutputType = Document

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(params_schema=self.get_params_schema(), **kwargs)

    @classmethod
    def name(cls) -> str:
        return "website_to_archive"

    @classmethod
    def category(cls) -> str:
        return "Website"

    @classmethod
    def key(cls) -> str:
        return "website"

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": "near_date",
                "type": "string",
                "description": "Find the one copy nearest to this date, for example: 2020-05-17.",
                "required": False,
            },
            {
                "name": "from_date",
                "type": "string",
                "description": "Only copies since this date: 2020, 2020-05 or 2020-05-17.",
                "required": False,
            },
            {
                "name": "to_date",
                "type": "string",
                "description": "Only copies up to this date, including it.",
                "required": False,
            },
            {
                "name": "max_snapshots",
                "type": "number",
                "description": f"How many copies to add, up to {MAX_SNAPSHOTS}.",
                "required": False,
                "default": str(DEFAULT_SNAPSHOTS),
            },
        ]

    def _query(self, url: str) -> Dict[str, str]:
        near, start, end = (
            parse_date(name, self.params.get(name))
            for name in ("near_date", "from_date", "to_date")
        )
        if start and end and start.ljust(8, "0") > end.ljust(8, "9"):
            raise ValueError("from_date is later than to_date")
        query = {
            "url": url,
            "output": "json",
            "fl": ",".join(FIELDS),
            # Not redirects and error pages
            "filter": "statuscode:200",
        }
        query |= {"from": start} if start else {}
        query |= {"to": end} if end else {}
        if near:
            return query | {
                # Without a time the archive takes the end of the day
                "closest": (near + "0101")[:8] + "120000",
                "sort": "closest",
                "limit": "1",
            }
        limit = self._limit()
        if start or end:
            # Different versions; one more tells whether there are others
            return query | {"collapse": "digest", "limit": str(limit + 1)}
        # An overview: one copy a year, the latest years
        return query | {"collapse": "timestamp:4", "limit": str(-limit)}

    def _limit(self) -> int:
        limit = int(self.params.get("max_snapshots") or DEFAULT_SNAPSHOTS)
        if not 1 <= limit <= MAX_SNAPSHOTS:
            raise ValueError(f"max_snapshots must be from 1 to {MAX_SNAPSHOTS}")
        return limit

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        for website in data:
            url = without_login(str(website.url))
            query = self._query(url)
            # In a thread, so that the scan can be stopped meanwhile
            response = await asyncio.to_thread(
                safe_get, CDX_URL, params=query, timeout=TIMEOUT
            )
            response.raise_for_status()
            # The first row are the names of the fields
            rows = response.json()[1:]
            if "collapse" in query and len(rows) > self._limit():
                rows = rows[: self._limit()]
                Logger.warn(
                    self.sketch_id,
                    {
                        "message": f"[wayback] Only the first {len(rows)} copies of {url} are added, there are more in this period."
                    },
                )
            documents = [to_document(*row) for row in rows]
            for document in documents:
                self.create_node(website)
                self.create_node(document)
                self.create_relationship(document, website, "SNAPSHOT_OF")
            self.log_graph_message(
                f"[wayback] {len(documents)} archived copies of {url}."
            )
            results.extend(documents)
        return results


# Make types available at module level for easy access
InputType = WebsiteToArchive.InputType
OutputType = WebsiteToArchive.OutputType
