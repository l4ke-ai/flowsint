import pytest
from tools import dockertool
from tools.network.subfinder import SubfinderTool


@pytest.mark.parametrize(
    "error, hint",
    [
        (PermissionError(13, "Permission denied"), "set DOCKER_GID"),
        (FileNotFoundError(2, "No such file"), "Is Docker running?"),
    ],
)
def test_error_tells_what_to_do(monkeypatch, error, hint):
    def from_env():
        raise error

    monkeypatch.setattr(dockertool, "from_env", from_env)

    with pytest.raises(RuntimeError) as raised:
        SubfinderTool()
    assert hint in str(raised.value)
