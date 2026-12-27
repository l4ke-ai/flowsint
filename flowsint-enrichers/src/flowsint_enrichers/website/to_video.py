"""A video publication, its channel and comments, read with yt-dlp.

Neither video nor audio is downloaded. See docs/video-enricher.md.
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import yt_dlp

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.document import Document
from flowsint_types.message import Message
from flowsint_types.social_account import SocialAccount
from flowsint_types.website import Website

PLATFORM = "youtube"
MAX_COMMENTS = 200
# What yt-dlp says about the files, which are not needed here
ABOUT_FILES = ("challenge", "formats", "format is not available", "JavaScript")


class _Warnings:
    """The logger of yt-dlp. Its warnings tell why a video cannot be read."""

    def __init__(self) -> None:
        self.messages: List[str] = []

    def debug(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        if not any(word in message for word in ABOUT_FILES):
            self.messages.append(message.removeprefix(f"[{PLATFORM}] "))

    def error(self, message: str) -> None:
        pass  # Raised as DownloadError too


def read_video(url: str, max_comments: int) -> Tuple[Dict[str, Any], List[str]]:
    """What yt-dlp knows about the video and its warnings."""
    warnings = _Warnings()
    options: Dict[str, Any] = {
        "logger": warnings,
        "skip_download": True,
        "ignore_no_formats_error": True,
        "noplaylist": True,
        # Only videos of this site: others are not checked, and an address given by
        # the user must not lead yt-dlp to any server
        "allowed_extractors": [f"^{PLATFORM}$"],
        "cachedir": False,
        "socket_timeout": 20,
        "retries": 2,
    }
    if max_comments:
        limits = [str(max_comments)] * 4
        options |= {
            "getcomments": True,
            "extractor_args": {
                PLATFORM: {"max_comments": limits, "comment_sort": ["top"]}
            },
        }
    with yt_dlp.YoutubeDL(options) as reader:
        info = reader.extract_info(url, download=False)
    return dict(info), warnings.messages


def iso_date(timestamp: Optional[float]) -> Optional[str]:
    if timestamp is None:
        return None
    return f"{datetime.fromtimestamp(timestamp, timezone.utc):%Y-%m-%dT%H:%M:%SZ}"


def channel_address(channel_id: str) -> str:
    """Unlike the name and the @handle, it does not change."""
    return f"https://www.youtube.com/channel/{channel_id}"


def to_document(info: Dict[str, Any]) -> Document:
    return Document(
        title=info["title"],
        nodeKey=f"{PLATFORM}:video:{info['id']}",
        doc_type="video",
        author=info.get("channel"),
        created_date=iso_date(info.get("timestamp")),
        keywords=info.get("tags") or None,
        source_url=info["webpage_url"],
        source=PLATFORM,  # type: ignore[call-arg]  # extra fields
        description=info.get("description") or None,
        duration=info.get("duration"),
        view_count=info.get("view_count"),
        like_count=info.get("like_count"),
        place=info.get("location"),
        retrieved_at=iso_date(datetime.now(timezone.utc).timestamp()),
    )


def to_channel(info: Dict[str, Any]) -> SocialAccount:
    return SocialAccount(
        profile_url=channel_address(info["channel_id"]),
        display_name=info.get("channel") or info["channel_id"],
        platform=PLATFORM,
        followers_count=info.get("channel_follower_count"),
        verified=info.get("channel_is_verified"),
        handle=info.get("uploader_id"),  # type: ignore[call-arg]
    )


def to_comment(comment: Dict[str, Any]) -> Tuple[SocialAccount, Message]:
    author = comment.get("author") or comment["author_id"]
    parent = comment.get("parent")
    account = SocialAccount(
        profile_url=channel_address(comment["author_id"]),
        display_name=author,
        platform=PLATFORM,
    )
    message = Message(
        nodeKey=f"{PLATFORM}:comment:{comment['id']}",
        message_id=comment["id"],
        content=comment["text"],
        sender=author,
        # The site shows only "2 years ago"
        timestamp=(iso_date(comment.get("timestamp")) or "")[:10] or None,
        platform=PLATFORM,
        message_type="comment",
        is_reply=parent != "root",
        parent_message_id=parent if parent != "root" else None,
    )
    return account, message


@flowsint_enricher
class WebsiteToVideo(Enricher):
    """[yt-dlp] Reads a YouTube video by its link: channel, description, date, comments. Does not download the video."""

    InputType = Website
    OutputType = Document

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(params_schema=self.get_params_schema(), **kwargs)

    @classmethod
    def name(cls) -> str:
        return "website_to_video"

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
                "name": "max_comments",
                "type": "number",
                "description": f"How many top comments to add with their authors, up to {MAX_COMMENTS}. 0 for none.",
                "required": False,
                "default": "0",
            }
        ]

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        limit = int(self.params.get("max_comments") or 0)
        if not 0 <= limit <= MAX_COMMENTS:
            raise ValueError(f"max_comments must be from 0 to {MAX_COMMENTS}")
        return [await self._read(website, limit) for website in data]

    async def _read(self, website: Website, limit: int) -> Document:
        try:
            # In a thread, so that the scan can be stopped meanwhile
            info, warnings = await asyncio.to_thread(
                read_video, str(website.url), limit
            )
        except yt_dlp.utils.DownloadError as error:
            if "No suitable extractor" in str(error):
                raise ValueError("only links to YouTube videos are supported") from None
            raise
        if not info.get("channel_id"):
            # yt-dlp makes up a title for a video that it could not read
            reason = "; ".join(warnings) or "no data"
            raise RuntimeError(f"YouTube did not show the video: {reason}")
        for warning in warnings:
            Logger.warn(self.sketch_id, {"message": f"[yt-dlp] {warning}"})

        video, channel = to_document(info), to_channel(info)
        self.create_node(website)
        self.create_node(video)
        self.create_node(channel)
        self.create_relationship(website, video, "HAS_VIDEO")
        self.create_relationship(channel, video, "PUBLISHED")
        if limit:
            self._save_comments(video, info.get("comments"), limit)
        return video

    def _save_comments(
        self, video: Document, comments: Optional[List[Dict[str, Any]]], limit: int
    ) -> None:
        if comments is None:
            Logger.warn(
                self.sketch_id,
                {"message": "[yt-dlp] The comments are turned off or not available."},
            )
            return
        saved: Dict[str, Message] = {}
        # A comment comes before the replies to it
        for comment in comments[:limit]:
            author, message = to_comment(comment)
            self.create_node(author)
            self.create_node(message)
            self.create_relationship(author, message, "WROTE")
            self.create_relationship(message, video, "COMMENT_ON")
            parent = saved.get(message.parent_message_id or "")
            if parent:
                self.create_relationship(message, parent, "REPLY_TO")
            saved[message.message_id] = message
        self.log_graph_message(
            f"[yt-dlp] {len(saved)} comments are added, no more than {limit} were asked for."
        )


# Make types available at module level for easy access
InputType = WebsiteToVideo.InputType
OutputType = WebsiteToVideo.OutputType
