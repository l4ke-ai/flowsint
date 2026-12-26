import json
import subprocess
from pathlib import Path

import pytest

from flowsint_enrichers.social.to_maigret import MaigretEnricher
from tests.fakes import failures, run_pipeline


def account(url, status="Claimed", **ids):
    return {"status": {"status": status, "url": url, "ids": ids}}


@pytest.fixture
def maigret(monkeypatch):
    """Set `maigret.reports[username]` to what the program writes for them."""

    class Maigret:
        reports: dict[str, object] = {}
        directories: list[Path] = []

        def run(self, command, **kwargs):
            program, username, *options, directory = command
            assert (program, options) == (
                "maigret",
                ["--timeout", "10", "-J", "simple", "-fo"],
            )
            self.directories.append(Path(directory))
            report = self.reports.get(username)
            if isinstance(report, Exception):
                raise report
            if report is None:
                return subprocess.CompletedProcess(
                    command, 2, "Start\n\x1b[31mNo sites\x1b[0m\n", "No update server\n"
                )
            path = Path(directory) / f"report_{username}_simple.json"
            path.write_text(report if isinstance(report, str) else json.dumps(report))
            return subprocess.CompletedProcess(command, 0, "", "")

    fake = Maigret()
    fake.reports, fake.directories = {}, []
    monkeypatch.setattr("subprocess.run", fake.run)
    return fake


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(MaigretEnricher)


@pytest.mark.asyncio
async def test_accounts_are_linked_to_their_own_username(enricher, maigret, graph):
    maigret.reports = {
        "ann": {
            "GitHub": account(
                "https://github.com/ann",
                fullname="Ann Lee",
                follower_count="7",
                following_count="3",
                public_repos_count="2",
                public_gists_count="1",
            ),
            "Absent": account("https://example.com/ann", status="Available"),
            "LeagueOfLegends": account("https://example.org/ann"),
        },
        "bob": {"GitLab": account("https://gitlab.com/bob")},
    }

    ann, bob = await run_pipeline(enricher, "ann", "bob")

    assert (ann.platform, ann.profile_url) == ("GitHub", "https://github.com/ann")
    assert (ann.followers_count, ann.following_count, ann.posts_count) == (7, 3, 3)
    assert (bob.id, bob.posts_count) == ("bob@GitLab", None)
    assert graph.edges == [
        ("ann", "HAS_SOCIAL_ACCOUNT", "Ann Lee (GitHub)"),
        ("bob", "HAS_SOCIAL_ACCOUNT", "bob@GitLab"),
    ]


@pytest.mark.asyncio
async def test_unreadable_counters_do_not_lose_the_account(enricher, maigret):
    maigret.reports["ann"] = {"X": account("https://x.com/ann", follower_count="1.2K")}

    [found] = await run_pipeline(enricher, "ann")

    assert (found.profile_url, found.followers_count) == ("https://x.com/ann", None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "report",
    [subprocess.TimeoutExpired("maigret", 100), FileNotFoundError("maigret"), "{"],
    ids=["timeout", "not installed", "broken report"],
)
async def test_failure_is_logged(enricher, maigret, log_records, report):
    maigret.reports["ann"] = report

    assert await run_pipeline(enricher, "ann") == []
    assert any("ann" in message for message in failures(log_records))


@pytest.mark.asyncio
async def test_error_exit_is_logged(enricher, maigret, log_records):
    assert await run_pipeline(enricher, "ann") == []

    [failure] = failures(log_records)
    assert failure.endswith("for ann with exit code 2: No sites No update server")


@pytest.mark.asyncio
async def test_failed_run_does_not_return_the_previous_report(enricher, maigret):
    maigret.reports["ann"] = {"GitHub": account("https://github.com/ann")}
    await run_pipeline(enricher, "ann")
    maigret.reports.clear()

    assert await run_pipeline(enricher, "ann") == []


@pytest.mark.asyncio
async def test_each_run_has_its_own_directory_and_removes_it(enricher, maigret):
    maigret.reports["ann"] = {"GitHub": account("https://github.com/ann")}

    await run_pipeline(enricher, "ann")
    await run_pipeline(enricher, "ann")

    first, second = maigret.directories
    assert first != second
    assert not first.exists() and not second.exists()
