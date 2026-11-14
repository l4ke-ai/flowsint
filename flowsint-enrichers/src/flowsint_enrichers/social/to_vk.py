import re
from typing import Any, Dict, List, Optional, Tuple

from flowsint_core.core.logger import Logger
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types import Individual, SocialAccount, Username

from .vk_base import PLATFORM, VkEnricherBase, is_vk_url, vk_ref_from_text
from .vk_client import (
    VkApiError,
    VkAuthError,
    VkCaptchaError,
    VkMethodUnavailableError,
    VkProfile,
    VkUnavailableError,
)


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
                state = "closed" if account.is_private else "open"
                if extra.get("vk_deactivated"):
                    state = f"hidden from the API: {extra['vk_deactivated']}"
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
            if name.isdigit():
                name = f"id{name}"  # resolveScreenName knows "id123", not "123"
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


# Statuses of an Individual <-> VK account match. "confirmed" is never set
# here: only a user does that, by editing match_status on the node.
POSSIBLE, PROBABLE, CONFIRMED, REJECTED = (
    "possible",
    "probable",
    "confirmed",
    "rejected",
)
_USER_DECISIONS = (CONFIRMED, REJECTED)
_CYRILLIC = re.compile(r"[а-я]")
_PATRONYMIC = re.compile(r"(вич|вна|ична|инична|оглы|кызы)$")


def _words(text: Optional[str]) -> List[str]:
    return re.findall(r"\w+", (text or "").casefold().replace("ё", "е"))


def search_query(ind: Individual) -> Optional[str]:
    """First and last name for users.search; VK has no patronymics."""
    if ind.first_name and ind.last_name:
        return f"{ind.first_name} {ind.last_name}"
    words = (ind.full_name or "").split()
    if len(words) == 3:
        # "Фамилия Имя Отчество" or "Имя Отчество Фамилия"; never the first
        # word, since surnames such as Шостакович end like a patronymic.
        for i in (2, 1):
            if _PATRONYMIC.search(words[i].casefold()):
                del words[i]
                break
    return " ".join(words[:2]) if len(words) >= 2 else None


def _vk_date(bdate: Optional[str]) -> Tuple[Optional[int], ...]:
    """VK bdate "D.M.YYYY" or "D.M" -> (day, month, year)."""
    parts = [int(p) for p in (bdate or "").split(".") if p.isdigit()]
    if len(parts) < 2:
        return (None, None, None)
    return (parts[0], parts[1], parts[2] if len(parts) > 2 else None)


def _iso_date(value: Optional[str]) -> Tuple[Optional[int], ...]:
    """Flowsint/Himera date "YYYY-MM-DD" or "YYYY" -> (day, month, year)."""
    m = re.fullmatch(r"(\d{4})(?:-(\d{2})-(\d{2}))?", (value or "").strip())
    if not m:
        return (None, None, None)
    year, month, day = m.groups()
    return (
        int(day) if day else None,
        int(month) if month else None,
        int(year),
    )


def _cities(ind: Individual) -> List[str]:
    cities = [ind.place_of_residence]
    if ind.current_address is not None:
        cities.append(getattr(ind.current_address, "city", None))
    return [" ".join(_words(c)) for c in cities if c]


def match_candidate(ind: Individual, profile: VkProfile) -> Tuple[str, List[str]]:
    """possible: name only; probable: name + birth date and/or city;
    rejected: name or birth date contradicts. Never confirmed."""
    evidence: List[str] = []
    name_words = set(_words(ind.full_name)) | set(_words(ind.first_name))
    name_words |= set(_words(ind.last_name))
    vk_name = _words(profile.first_name) + _words(profile.last_name)
    vk_cyrillic = bool(_CYRILLIC.search(" ".join(vk_name)))
    if vk_name and vk_cyrillic != bool(_CYRILLIC.search(" ".join(name_words))):
        # Transliterated name ("Ivan" vs "ИВАН"): not compared, not rejected.
        evidence.append("ФИО (другой алфавит, не сверено)")
    elif not vk_name or not set(vk_name) <= name_words:
        return REJECTED, ["противоречие: ФИО"]
    else:
        evidence.append("ФИО")

    vk_d, vk_m, vk_y = _vk_date(profile.birth_date)
    d, m, y = _iso_date(ind.birth_date)
    if vk_d and d:
        if (vk_d, vk_m) != (d, m) or (vk_y and y and vk_y != y):
            return REJECTED, evidence + ["противоречие: дата рождения"]
        evidence.append("дата рождения")
    elif vk_y and y:
        if vk_y != y:
            return REJECTED, evidence + ["противоречие: год рождения"]
        evidence.append("год рождения")

    # A different city is no contradiction: people move.
    if profile.city and " ".join(_words(profile.city)) in _cities(ind):
        evidence.append("город")

    return (PROBABLE if len(evidence) > 1 else POSSIBLE), evidence


@flowsint_enricher
class IndividualToVk(VkEnricherBase):
    """[VK] Search VK profiles by full name (users.search, needs a VK user token). Candidates are never confirmed automatically."""

    InputType = Individual
    OutputType = SocialAccount
    TOKEN_PARAM = "VK_USER_TOKEN"
    TOKEN_DESCRIPTION = (
        "VK user access token (users.search does not accept a service key). "
        "Falls back to the VK_USER_TOKEN environment variable."
    )

    @classmethod
    def name(cls) -> str:
        return "individual_to_vk"

    @classmethod
    def key(cls) -> str:
        return "full_name"

    async def scan(self, data: List[Individual]) -> List[SocialAccount]:
        results: List[SocialAccount] = []
        self._links: List[Tuple[Individual, SocialAccount]] = []
        client = self.vk_client()
        if client is None:
            return results
        for ind in data:
            query = search_query(ind)
            if query is None:
                Logger.warn(
                    self.sketch_id,
                    {"message": f"{ind.nodeLabel}: need first and last name."},
                )
                continue
            try:
                candidates = await client.search_users(query)
            except VkMethodUnavailableError as e:
                Logger.error(
                    self.sketch_id,
                    {
                        "message": "VK users.search is not available with this "
                        f"token (needs a user token in {self.TOKEN_PARAM}): {e}"
                    },
                )
                break
            except (VkAuthError, VkCaptchaError) as e:
                Logger.error(self.sketch_id, {"message": str(e)})
                break
            except (VkApiError, VkUnavailableError) as e:
                Logger.error(self.sketch_id, {"message": f"{query}: {e}"})
                continue
            rejected = 0
            for profile in candidates:
                status, evidence = match_candidate(ind, profile)
                if status == REJECTED:
                    rejected += 1
                    continue
                existing = self.existing_node(profile)
                extra: Dict[str, Any] = {
                    "match_evidence": evidence,
                    "matched_individual": ind.nodeLabel,
                }
                # Never overwrite a decision the user made on the node.
                if existing.get("match_status") not in _USER_DECISIONS:
                    extra["match_status"] = status
                account = self.to_account(profile, existing.get("label"), **extra)
                self._links.append((ind, account))
                results.append(account)
            Logger.info(
                self.sketch_id,
                {
                    "message": f"{ind.nodeLabel}: {len(candidates)} VK candidates, "
                    f"{rejected} rejected by contradicting data."
                },
            )
        return results

    def postprocess(
        self, results: List[SocialAccount], input_data: Optional[List] = None
    ) -> List[SocialAccount]:
        for ind, account in getattr(self, "_links", []):
            try:
                self.create_node(account)
                self.create_relationship(ind, account, "POSSIBLE_SOCIAL_ACCOUNT")
                status = (account.model_extra or {}).get("match_status", "kept")
                self.log_graph_message(
                    f"{ind.nodeLabel} -> VK {account.nodeLabel} ({status})"
                )
            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {"message": f"Failed to write {account.nodeLabel}: {e}"},
                )
        return results


InputType = SocialAccountToVk.InputType
OutputType = SocialAccountToVk.OutputType
