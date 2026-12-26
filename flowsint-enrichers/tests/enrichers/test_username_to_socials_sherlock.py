import subprocess
from pathlib import Path

import pytest

from flowsint_enrichers.social.to_sherlock import SherlockEnricher
from tests.fakes import failures, run_pipeline


@pytest.fixture
def sherlock(monkeypatch):
    """`sherlock[username]` is the report, or an exit code, or an exception."""
    reports: dict[str, object] = {}

    def run(command, **kwargs):
        program, username, *options, output = command
        # The site list Sherlock downloads by default crashes this version
        assert (program, options) == (
            "sherlock",
            ["--local", "--timeout", "10", "-o"],
        )
        report = reports[username]
        if isinstance(report, Exception):
            raise report
        if isinstance(report, str):
            Path(output).write_text(report)
        code = report if isinstance(report, int) else 0
        stdout = "progress\nsherlock stdout" if code else ""
        return subprocess.CompletedProcess(command, code, stdout, "sherlock stderr")

    monkeypatch.setattr("subprocess.run", run)
    return reports


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(SherlockEnricher)


@pytest.mark.asyncio
async def test_accounts_are_linked_to_their_own_username(enricher, sherlock, graph):
    sherlock["ann"] = (
        "https://github.com/ann\nhttps://gitlab.com/ann\n"
        "Total Websites Username Detected On : 2\n"
    )
    sherlock["bob"] = "https://github.com/bob\n"

    accounts = await run_pipeline(enricher, "ann", "bob")

    assert [a.profile_url for a in accounts] == [
        "https://github.com/ann",
        "https://gitlab.com/ann",
        "https://github.com/bob",
    ]
    assert graph.edges == [
        ("ann", "HAS_SOCIAL_ACCOUNT", "ann@github.com"),
        ("ann", "HAS_SOCIAL_ACCOUNT", "ann@gitlab.com"),
        ("bob", "HAS_SOCIAL_ACCOUNT", "bob@github.com"),
    ]


@pytest.mark.asyncio
async def test_no_accounts_is_an_empty_result(enricher, sherlock, graph, log_records):
    sherlock["ann"] = "Total Websites Username Detected On : 0\n"

    assert await run_pipeline(enricher, "ann") == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome, message",
    [
        (1, "sherlock stdout sherlock stderr"),
        (0, "did not produce"),
        (subprocess.TimeoutExpired("sherlock", 100), "timed out"),
        (FileNotFoundError("sherlock"), "Unexpected error"),
    ],
    ids=["error exit", "no report", "timeout", "not installed"],
)
async def test_failure_is_logged(enricher, sherlock, log_records, outcome, message):
    sherlock["ann"] = outcome

    assert await run_pipeline(enricher, "ann") == []
    assert any(message in failure for failure in failures(log_records))


@pytest.mark.asyncio
async def test_failed_run_does_not_return_the_previous_report(enricher, sherlock):
    sherlock["ann"] = "https://github.com/ann\n"
    await run_pipeline(enricher, "ann")
    sherlock["ann"] = 1

    assert await run_pipeline(enricher, "ann") == []


@pytest.mark.asyncio
async def test_each_run_has_its_own_directory_and_removes_it(enricher, monkeypatch):
    directories = []

    def run(command, **kwargs):
        directories.append(Path(command[-1]).parent)
        Path(command[-1]).write_text("https://github.com/ann\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("subprocess.run", run)
    await run_pipeline(enricher, "ann")
    await run_pipeline(enricher, "ann")

    first, second = directories
    assert first != second
    assert not first.exists() and not second.exists()
