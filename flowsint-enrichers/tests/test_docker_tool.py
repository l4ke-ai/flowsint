"""A container that never ends must not keep the worker busy for ever."""

import threading
from typing import Any

import pytest
from docker.errors import ContainerError
from tools.dockertool import DockerTool
from tools.network.subfinder import SubfinderTool


class Hangs:
    """A Docker client whose container runs until it is killed."""

    def __init__(self) -> None:
        self.images = self.containers = self
        self.killed = threading.Event()
        self.started: list[str] = []

    def pull(self, image: str) -> None:
        pass

    def run(self, image: str, name: str, **kwargs: Any) -> bytes:
        self.started.append(name)
        assert self.killed.wait(10)
        raise ContainerError(name, 137, kwargs["command"], image, b"")

    def get(self, name: str) -> "Hangs":
        assert name in self.started
        return self

    def kill(self) -> None:
        self.killed.set()


def test_container_that_hangs_is_killed_and_not_run_again(monkeypatch):
    docker = Hangs()
    monkeypatch.setattr("tools.dockertool.from_env", lambda: docker)
    with pytest.raises(RuntimeError, match="did not finish in 0 seconds"):
        DockerTool.launch(SubfinderTool(), "-d example.com", timeout=0.05)

    assert len(docker.started) == 1
