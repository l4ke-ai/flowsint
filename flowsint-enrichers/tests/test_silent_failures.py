"""A failure of a source must not look like "nothing found".

The outcome of a scan depends on the errors that the enricher raises or gives to
Logger.error(). A handler that catches everything and does neither turns a failure
into the status "Completed".
"""

import ast
from pathlib import Path

import flowsint_enrichers

ROOT = Path(flowsint_enrichers.__path__[0])
# What may be anything: a refused request, a wrong key, a changed answer
BROAD = {"Exception", "BaseException", "requests.RequestException", ""}

# Checked by hand: the file, the function and why nothing is lost
ALLOWED = {
    # One wrong address in the answer of dnsx, the others are used
    ("domain/to_dns.py", "scan"),
    # A site that does not answer is the result: "active" is False
    ("domain/to_website.py", "scan"),
    # Compares two addresses, asks nobody
    ("website/to_crawler.py", "is_same_domain"),
    # One wrong email or phone on a page, with a warning in the log
    ("website/to_crawler.py", "scan"),
    # Remembers the error, get_enricher() tells about it
    ("registry.py", "load_all_enrichers"),
}


def reports(handler: ast.ExceptHandler) -> bool:
    for node in ast.walk(handler):
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Attribute) and ast.unparse(node) == "Logger.error":
            return True
    return False


def silent_handlers():
    for path in ROOT.rglob("*.py"):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.ExceptHandler) or reports(node):
                    continue
                caught = ast.unparse(node.type) if node.type else ""
                if caught in BROAD:
                    yield str(path.relative_to(ROOT)), function.name


def test_every_failure_is_reported():
    assert set(silent_handlers()) == ALLOWED
