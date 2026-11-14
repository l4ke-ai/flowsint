from typing import List, Optional, Tuple

from flowsint_core.core.logger import Logger
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types import SocialAccount, Username

from .vk_base import PLATFORM, VkEnricherBase, is_vk_url, vk_ref_from_text
from .vk_client import VkApiError, VkAuthError, VkCaptchaError, VkUnavailableError


def vk_ref_of_account(account: SocialAccount) -> Optional[str]:
    """users.get reference of a VK SocialAccount, or None if it is not VK."""
    extra = account.model_extra or {}
    if extra.get("vk_id"):
        return str(extra["vk_id"])
    if is_vk_url(account.profile_url):
        return vk_ref_from_text(account.profile_url)
    platform = (account.platform or "").strip().lower()
    if platform in (PLATFORM, "vkontakte", "вконтакте", "vk.com") and account.username:
        return vk_ref_from_text(account.username.value)
    return None


@flowsint_enricher
class SocialAccountToVk(VkEnricherBase):
    """[VK] Enrich a VK profile (URL, id or screen name) with public data from the official VK API."""

    InputType = SocialAccount
    OutputType = SocialAccount

    @classmethod
    def name(cls) -> str:
        return "socialaccount_to_vk"

    @classmethod
    def key(cls) -> str:
        return "profile_url"

    async def scan(self, data: List[SocialAccount]) -> List[SocialAccount]:
        results: List[SocialAccount] = []
        client = self.vk_client()
        if client is None:
            return results
        for account in data:
            ref = vk_ref_of_account(account)
            if ref is None:
                Logger.warn(
                    self.sketch_id,
                    {"message": f"{account.nodeLabel}: not a VK profile, skipped."},
                )
                continue
            try:
                profile = await client.get_profile(ref)
            except (VkAuthError, VkCaptchaError) as e:
                # Every next call would fail the same way.
                Logger.error(self.sketch_id, {"message": str(e)})
                break
            except (VkApiError, VkUnavailableError) as e:
                Logger.error(self.sketch_id, {"message": f"{ref}: {e}"})
                continue
            if profile is None:
                Logger.info(
                    self.sketch_id, {"message": f"VK profile '{ref}' not found."}
                )
                continue
            # Update the selected node itself (its label is the MERGE key).
            results.append(self.to_account(profile, account.nodeLabel))
        return results

    def postprocess(
        self, results: List[SocialAccount], input_data: Optional[List] = None
    ) -> List[SocialAccount]:
        for account in results:
            try:
                self.create_node(account)
                extra = account.model_extra or {}
                state = extra.get("vk_deactivated") or (
                    "closed" if account.is_private else "open"
                )
                self.log_graph_message(
                    f"{account.nodeLabel}: VK id{extra.get('vk_id')} ({state})"
                )
            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {"message": f"Failed to write {account.nodeLabel}: {e}"},
                )
        return results


@flowsint_enricher
class UsernameToVk(VkEnricherBase):
    """[VK] Find the VK user profile whose short name (screen_name) equals the username."""

    InputType = Username
    OutputType = SocialAccount

    @classmethod
    def name(cls) -> str:
        return "username_to_vk"

    @classmethod
    def key(cls) -> str:
        return "username"

    async def scan(self, data: List[Username]) -> List[SocialAccount]:
        results: List[SocialAccount] = []
        self._links: List[Tuple[Username, SocialAccount]] = []
        client = self.vk_client()
        if client is None:
            return results
        for username in data:
            name = vk_ref_from_text(username.value)
            if name is None:
                continue
            try:
                resolved = await client.resolve_screen_name(name)
                if resolved is None or resolved.get("type") != "user":
                    # A free name or a group/app page: nothing to link.
                    Logger.info(
                        self.sketch_id,
                        {"message": f"No VK user profile named '{name}'."},
                    )
                    continue
                profile = await client.get_profile(str(resolved["object_id"]))
            except (VkAuthError, VkCaptchaError) as e:
                Logger.error(self.sketch_id, {"message": str(e)})
                break
            except (VkApiError, VkUnavailableError) as e:
                Logger.error(self.sketch_id, {"message": f"{name}: {e}"})
                continue
            if profile is None:
                continue
            account = self.to_account(profile, self.existing_label(profile))
            # Same nickname is a lead, not proof of who owns the account.
            self._links.append((username, account))
            results.append(account)
        return results

    def postprocess(
        self, results: List[SocialAccount], input_data: Optional[List] = None
    ) -> List[SocialAccount]:
        for username, account in getattr(self, "_links", []):
            try:
                self.create_node(account)
                self.create_relationship(username, account, "HAS_SOCIAL_ACCOUNT")
                self.log_graph_message(f"{username.value} -> VK {account.nodeLabel}")
            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {"message": f"Failed to write {account.nodeLabel}: {e}"},
                )
        return results


InputType = SocialAccountToVk.InputType
OutputType = SocialAccountToVk.OutputType
