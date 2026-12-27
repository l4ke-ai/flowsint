"""A public Instagram profile and its last posts, read with Instaloader without a login.

Photos and videos are not downloaded. See docs/instagram-enricher.md.
"""

import asyncio
import re
from datetime import datetime, timezone
from itertools import islice
from typing import Any, Dict, List, Optional, Tuple

import instaloader
from instaloader.exceptions import (
    AbortDownloadException,
    InstaloaderException,
    LoginRequiredException,
    ProfileNotExistsException,
)

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.document import Document
from flowsint_types.social_account import SocialAccount
from flowsint_types.username import Username

# As Sherlock names it, so that both find the same node
PLATFORM = "instagram.com"
# Every post is one more request, and Instagram soon stops answering visitors
MAX_POSTS = 12
TITLE_LENGTH = 80


class _NoWaiting(instaloader.RateController):
    """By default Instaloader sleeps for up to half an hour when it asks too often."""

    def sleep(self, secs: float) -> None:
        raise instaloader.ConnectionException(
            f"too many requests, Instagram may answer again in {round(secs / 60) or 1} min"
        )


def new_client() -> instaloader.Instaloader:
    return instaloader.Instaloader(
        quiet=True,
        max_connection_attempts=1,
        request_timeout=30,
        rate_controller=_NoWaiting,
    )


def iso_date(moment: datetime) -> str:
    return f"{moment:%Y-%m-%dT%H:%M:%SZ}"


def now() -> str:
    return iso_date(datetime.now(timezone.utc))


def to_account(profile: instaloader.Profile) -> SocialAccount:
    return SocialAccount(
        username=profile.username,
        platform=PLATFORM,
        profile_url=f"https://www.instagram.com/{profile.username}/",
        display_name=profile.full_name or None,
        bio=profile.biography or None,
        followers_count=profile.followers,
        following_count=profile.followees,
        verified=profile.is_verified,
        is_private=profile.is_private,
        # Stays the same when the user name changes
        instagram_id=str(profile.userid),  # type: ignore[call-arg]  # extra fields
        retrieved_at=now(),
    )


def to_document(post: instaloader.Post) -> Document:
    text = (post.caption or "").strip()
    first_line = text.split("\n", 1)[0]
    title = first_line[:TITLE_LENGTH] + "…" * (len(first_line) > TITLE_LENGTH)
    return Document(
        title=title or f"Instagram {post.shortcode}",
        nodeKey=f"instagram:post:{post.shortcode}",
        doc_type="post",
        author=post.owner_username,
        created_date=iso_date(post.date_utc),
        keywords=post.caption_hashtags or None,
        source_url=f"https://www.instagram.com/p/{post.shortcode}/",
        source=PLATFORM,  # type: ignore[call-arg]  # extra fields
        description=text or None,
        like_count=post.likes,
        comment_count=post.comments,
        retrieved_at=now(),
    )


def read_profile(
    name: str, max_posts: int
) -> Tuple[SocialAccount, List[Document], Optional[str]]:
    """The profile, its last posts and why there are fewer posts than asked for."""
    client = new_client()
    profile = instaloader.Profile.from_username(client.context, name)
    account = to_account(profile)
    posts: List[Document] = []
    if not max_posts:
        return account, posts, None
    if profile.is_private:
        return account, posts, "the profile is private"
    try:
        for post in islice(profile.get_posts(), max_posts):
            posts.append(to_document(post))
    except LoginRequiredException:
        return account, posts, "Instagram asks to log in"
    except (InstaloaderException, AbortDownloadException) as error:
        return account, posts, str(error)
    return account, posts, None


@flowsint_enricher
class UsernameToInstagram(Enricher):
    """[Instaloader] Reads the public Instagram profile with this username and its last posts, without a login."""

    InputType = Username
    OutputType = SocialAccount

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(params_schema=self.get_params_schema(), **kwargs)

    @classmethod
    def name(cls) -> str:
        return "username_to_instagram"

    @classmethod
    def category(cls) -> str:
        return "social"

    @classmethod
    def key(cls) -> str:
        return "username"

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": "max_posts",
                "type": "number",
                "description": f"How many last posts to add, up to {MAX_POSTS}. 0 for none.",
                "required": False,
                "default": "0",
            }
        ]

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        limit = int(self.params.get("max_posts") or 0)
        if not 0 <= limit <= MAX_POSTS:
            raise ValueError(f"max_posts must be from 0 to {MAX_POSTS}")
        results: List[OutputType] = []
        for username in data:
            if not re.fullmatch(r"[\w.]{1,30}", username.value, re.ASCII):
                raise ValueError("this cannot be an Instagram username")
            try:
                # In a thread, so that the scan can be stopped meanwhile
                account, posts, problem = await asyncio.to_thread(
                    read_profile, username.value, limit
                )
            except ProfileNotExistsException:
                # Instagram answers the same when it hides a profile from visitors
                self._warn(
                    f"No profile {username.value} is shown without a login. It may still exist."
                )
                continue
            self._save(username, account, posts)
            if problem:
                self._warn(f"{len(posts)} posts of {limit} are added: {problem}.")
            results.append(account)
        return results

    def _save(
        self, username: Username, account: SocialAccount, posts: List[Document]
    ) -> None:
        self.create_node(username)
        self.create_node(account)
        self.create_relationship(username, account, "HAS_SOCIAL_ACCOUNT")
        for post in posts:
            self.create_node(post)
            # A post made together with others is shown by all of them
            own = (post.author or "").lower() == account.username.value.lower()
            self.create_relationship(
                account, post, "PUBLISHED" if own else "CO_PUBLISHED"
            )
        self.log_graph_message(
            f"[Instaloader] {account.username.value}: the profile and {len(posts)} posts are added."
        )

    def _warn(self, message: str) -> None:
        Logger.warn(self.sketch_id, {"message": f"[Instaloader] {message}"})


# Make types available at module level for easy access
InputType = UsernameToInstagram.InputType
OutputType = UsernameToInstagram.OutputType
