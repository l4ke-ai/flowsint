"""The video, the people and the comments are invented."""

from typing import Any

import pytest
import yt_dlp

from flowsint_core.core.enums import EventLevel
from flowsint_enrichers.website import to_video
from flowsint_enrichers.website.to_video import WebsiteToVideo
from tests.fakes import run_pipeline

PAGE = "https://www.youtube.com/watch?v=aaaaaaaaaaa"
CHANNEL = "https://www.youtube.com/channel/"
INFO = {
    "id": "aaaaaaaaaaa",
    "title": "Выдуманное видео",
    "description": "Описание",
    "channel": "Выдуманный канал",
    "channel_id": "UC-channel",
    "channel_follower_count": 5,
    "channel_is_verified": True,
    "uploader_id": "@invented",
    "timestamp": 1700000000,
    "tags": ["тег"],
    "duration": 19,
    "view_count": 7,
    "webpage_url": PAGE,
}


def comment(number: int, parent: str = "root", **fields: Any) -> dict[str, Any]:
    return {
        "id": f"c{number}",
        "parent": parent,
        "text": f"Текст {number}",
        "author": f"@person{number}",
        "author_id": f"UC-{number}",
        "timestamp": 1700000000,
        **fields,
    }


class FakeYoutubeDL:
    """Gives the prepared answer and remembers the options."""

    options: dict[str, Any] = {}
    answer: Any = INFO
    warnings: list[str] = []

    def __init__(self, options: dict[str, Any]) -> None:
        type(self).options = options

    def __enter__(self) -> "FakeYoutubeDL":
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def extract_info(self, url: str, download: bool) -> Any:
        assert not download
        for warning in self.warnings:
            self.options["logger"].warning(warning)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def youtube(monkeypatch):
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYoutubeDL)

    def answer(value: Any = INFO, *warnings: str) -> type[FakeYoutubeDL]:
        monkeypatch.setattr(FakeYoutubeDL, "answer", value)
        monkeypatch.setattr(FakeYoutubeDL, "warnings", list(warnings))
        return FakeYoutubeDL

    answer()
    return answer


@pytest.fixture
def make(make_enricher):
    return lambda **params: make_enricher(WebsiteToVideo, params=params)


@pytest.mark.asyncio
async def test_video_and_its_channel(make, youtube, graph):
    [video] = await run_pipeline(make(), PAGE)

    assert (
        video.model_dump(exclude_none=True).items()
        >= {
            "nodeLabel": "Выдуманное видео",
            "nodeKey": "youtube:video:aaaaaaaaaaa",
            "doc_type": "video",
            "author": "Выдуманный канал",
            "created_date": "2023-11-14T22:13:20Z",
            "description": "Описание",
            "source_url": PAGE,
            "duration": 19,
        }.items()
    )
    channel = graph.nodes[-1]
    assert channel.compute_key() == CHANNEL + "UC-channel"
    assert (channel.followers_count, channel.handle) == (5, "@invented")
    assert graph.edges == [
        (PAGE, "HAS_VIDEO", "Выдуманное видео"),
        ("Выдуманный канал", "PUBLISHED", "Выдуманное видео"),
    ]


@pytest.mark.asyncio
async def test_only_the_description_of_the_video_is_requested(make, youtube):
    await run_pipeline(make(), PAGE)

    options = FakeYoutubeDL.options
    assert options["skip_download"]
    assert options["allowed_extractors"] == ["^youtube$"]
    assert "getcomments" not in options


@pytest.mark.asyncio
async def test_comments_and_replies(make, youtube, graph):
    youtube({**INFO, "comments": [comment(1), comment(2, "c1"), comment(3)]})

    await run_pipeline(make(max_comments="2"), PAGE)

    assert FakeYoutubeDL.options["getcomments"]
    limits = FakeYoutubeDL.options["extractor_args"]["youtube"]["max_comments"]
    assert limits == ["2"] * 4
    # The limit holds even if more are given
    assert graph.edges[2:] == [
        ("@person1", "WROTE", "Текст 1"),
        ("Текст 1", "COMMENT_ON", "Выдуманное видео"),
        ("@person2", "WROTE", "Текст 2"),
        ("Текст 2", "COMMENT_ON", "Выдуманное видео"),
        ("Текст 2", "REPLY_TO", "Текст 1"),
    ]
    reply = graph.nodes[-1]
    assert (reply.nodeKey, reply.is_reply) == ("youtube:comment:c2", True)
    assert (reply.parent_message_id, reply.timestamp) == ("c1", "2023-11-14")


@pytest.mark.asyncio
async def test_two_comments_of_a_person_are_of_one_account(make, youtube, graph):
    same = {"author_id": "UC-same"}
    youtube({**INFO, "comments": [comment(1, **same), comment(2, **same)]})

    await run_pipeline(make(max_comments="5"), PAGE)

    keys = [
        n.compute_key() for n in graph.nodes[3:] if n.platform and hasattr(n, "bio")
    ]
    assert keys == [CHANNEL + "UC-same"] * 2


@pytest.mark.asyncio
async def test_comments_that_are_turned_off_are_reported(make, youtube, log_records):
    youtube({**INFO, "comments": None})

    assert await run_pipeline(make(max_comments="5"), PAGE)

    assert any("turned off" in str(record) for record in log_records)


@pytest.mark.asyncio
async def test_video_that_cannot_be_read_is_a_failure(make, youtube, graph):
    # This is how yt-dlp describes a removed video
    youtube(
        {"id": "aaaaaaaaaaa", "title": "youtube video #aaaaaaaaaaa"},
        "[youtube] This video is unavailable",
        "No video formats found!",
        "Requested format is not available",
    )
    enricher = make()

    assert await enricher.execute([{"url": PAGE}]) == []

    assert enricher.outcome == EventLevel.FAILED
    assert enricher.errors[0].endswith(
        "YouTube did not show the video: This video is unavailable"
    )
    assert graph.nodes == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error, reason",
    [
        ("No suitable extractor found for URL x", "only links to YouTube videos"),
        ("Unable to download webpage: timed out", "timed out"),
        ("HTTP Error 429: Too Many Requests", "429"),
    ],
)
async def test_errors_fail_the_scan(make, youtube, error, reason):
    youtube(yt_dlp.utils.DownloadError(f"ERROR: {error}"))
    enricher = make()

    await enricher.execute([{"url": PAGE}])

    assert enricher.outcome == EventLevel.FAILED
    assert reason in enricher.errors[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["-1", "201"])
async def test_limit_of_comments_is_checked(make, youtube, value):
    enricher = make(max_comments=value)

    await enricher.execute([{"url": PAGE}])

    assert "from 0 to 200" in enricher.errors[0]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/watch?v=aaaaaaaaaaa",
        "https://example.com/video.mp4",
        "https://www.youtube.com/@invented",
    ],
)
def test_other_addresses_are_refused_without_a_request(url):
    """With the real yt-dlp: any request would fail the test with another error."""
    with pytest.raises(yt_dlp.utils.DownloadError, match="No suitable extractor"):
        to_video.read_video(url, 0)
