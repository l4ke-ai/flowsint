"""Shared plumbing of the VK enrichers: token, graph lookup by VK id, mapping."""

import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.graph import GraphService
from flowsint_core.core.logger import Logger
from flowsint_core.core.vault import VaultProtocol
from flowsint_types import SocialAccount

from .vk_client import VkClient, VkProfile

PLATFORM = "vk"
# vk.com/id123, https://m.vk.com/name, vk.ru/name/ ...
_VK_URL = re.compile(
    r"^(?:https?://)?(?:m\.|www\.)?vk\.(?:com|ru)/([A-Za-z0-9_.]+)/?(?:[?#].*)?$",
    re.IGNORECASE,
)


def vk_ref_from_text(text: Optional[str]) -> Optional[str]:
    """VK URL / idNNN / NNN / screen_name -> users.get reference, else None."""
    if not text:
        return None
    text = text.strip().lstrip("@")
    m = _VK_URL.match(text)
    ref = m.group(1) if m else text
    if re.fullmatch(r"id\d+", ref, re.IGNORECASE):
        return ref[2:]
    if re.fullmatch(r"\d+|[A-Za-z0-9_.]{2,64}", ref):
        return ref
    return None


def is_vk_url(text: Optional[str]) -> bool:
    return bool(text and _VK_URL.match(text.strip()))


class VkEnricherBase(Enricher):
    """Not registered itself: subclasses add @flowsint_enricher."""

    TOKEN_PARAM = "VK_ACCESS_TOKEN"
    TOKEN_DESCRIPTION = (
        "VK API access token (service key of your VK app). "
        "Falls back to the VK_ACCESS_TOKEN environment variable."
    )

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
        graph_service: Optional[GraphService] = None,
        client: Optional[VkClient] = None,
    ):
        super().__init__(
            sketch_id=sketch_id,
            scan_id=scan_id,
            params_schema=self.get_params_schema(),
            vault=vault,
            params=params,
            graph_service=graph_service,
        )
        self._client = client  # injected in tests

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": cls.TOKEN_PARAM,
                "type": "vaultSecret",
                "description": cls.TOKEN_DESCRIPTION,
                "required": False,
            }
        ]

    @classmethod
    def category(cls) -> str:
        return "social"

    def vk_client(self) -> Optional[VkClient]:
        if self._client is not None:
            return self._client
        token = self.get_secret(self.TOKEN_PARAM, os.getenv(self.TOKEN_PARAM))
        if not token:
            Logger.error(
                self.sketch_id,
                {
                    "message": f"{self.name()}: no VK token. Add '{self.TOKEN_PARAM}' "
                    "in the Vault or set the environment variable."
                },
            )
            return None
        self._client = VkClient(token=token)
        return self._client

    def existing_node(self, profile: VkProfile) -> Dict[str, Any]:
        """{label, match_status} of a SocialAccount already in the sketch for
        this VK account: same vk_id first, else same profile URL (Himera
        imports). Empty dict if none."""
        refs = [f"id{profile.vk_id}"]
        if profile.screen_name:
            refs.append(re.escape(profile.screen_name.lower()))
        url_re = rf"(https?://)?(m\.|www\.)?vk\.(com|ru)/({'|'.join(refs)})/?"
        rows = self.graph_service.query(
            """
            MATCH (n:socialaccount {sketch_id: $sketch_id})
            WHERE n.deleted_at IS NULL
              AND (n.`nodeProperties.vk_id` = $vk_id
                   OR toLower(n.`nodeProperties.profile_url`) =~ $url_re)
            RETURN n.nodeLabel AS label,
                   n.`nodeProperties.match_status` AS match_status
            ORDER BY CASE WHEN n.`nodeProperties.vk_id` = $vk_id THEN 0 ELSE 1 END
            LIMIT 1
            """,
            {"sketch_id": self.sketch_id, "vk_id": profile.vk_id, "url_re": url_re},
        )
        return dict(rows[0]) if rows else {}

    def existing_label(self, profile: VkProfile) -> Optional[str]:
        return self.existing_node(profile).get("label")

    def to_account(
        self, profile: VkProfile, node_label: Optional[str], **extra: Any
    ) -> SocialAccount:
        # deactivated (deleted/banned) comes with a placeholder name ("DELETED",
        # "Blocked user"); a live page closed to apps is reported as banned too,
        # so keep the raw flag only and never write the placeholder.
        name = None if profile.deactivated else (profile.full_name or None)
        fields: Dict[str, Any] = dict(
            nodeLabel=node_label
            or (f"{name} (VK id{profile.vk_id})" if name else f"VK id{profile.vk_id}"),
            username=profile.screen_name or f"id{profile.vk_id}",
            platform=PLATFORM,
            display_name=name,
            profile_url=profile.profile_url,
            profile_picture_url=profile.photo_url,
            location=profile.city,
            bio=profile.status,
            is_private=profile.is_closed,
            vk_id=profile.vk_id,
            screen_name=profile.screen_name,
            birth_date=profile.birth_date,
            vk_deactivated=profile.deactivated,
            source=PLATFORM,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            **extra,
        )
        # Unset fields are skipped on write (SET n += props), so a None here
        # would erase a value another source (e.g. Himera) already stored.
        return SocialAccount(**{k: v for k, v in fields.items() if v is not None})
