"""Compares work/out/<engine>/ with the reference texts."""

import json
import re
import statistics
from pathlib import Path

from rapidfuzz.distance import Levenshtein

WORK = Path(__file__).parent / "work"
# The engine of file_to_text must not become worse than on 2026-12-27
ENGINE = "tesseract"
WORST_CER = 0.13
LEAST_NUMBERS = 0.73


def normal(text):
    """Markup of the reference, spaces, ё and the kind of quotes and dashes do not count."""
    text = re.sub(r"<[^>]+>|\*\*|^#+ |^[=\-_ ]{3,}$|`", " ", text, flags=re.M)
    text = re.sub(r"[|_]+", " ", text).replace("ё", "е").replace("Ё", "Е")
    text = re.sub(r"[«»“”„]", '"', text)
    return " ".join(re.sub(r"[–—−]", "-", text).split())


def numbers(text):
    return re.findall(r"\d[\d.,/\-]*\d|\d", text)


def found(expected, actual):
    """The share of the expected items that are in the text, in any order."""
    left, hits = list(actual), 0
    for item in expected:
        if item in left:
            left.remove(item)
            hits += 1
    return hits / len(expected) if expected else None


def score(reference, text):
    a, b = normal(reference), normal(text)
    return {
        "cer": Levenshtein.distance(a, b) / len(a),
        "wer": Levenshtein.distance(a.split(), b.split()) / len(a.split()),
        "words": found(a.split(), b.split()),
        "numbers": found(numbers(a), numbers(b)),
    }


def check():
    text = "Договор № 15 от 01.02.2025 на сумму 85,00 руб."
    assert score(text, f"**{text}**\n=====")["cer"] == 0
    assert score(text, "")["cer"] == 1
    assert 0 < score(text, text.replace("о", "0"))["cer"] < 0.2
    assert score(text, text.replace("85", "88"))["numbers"] == 2 / 3


if __name__ == "__main__":
    check()
    truth = json.loads((WORK / "truth.json").read_text())
    print("engine | pages | CER | median CER | WER | words | numbers | s/page | MB")
    for folder in sorted((WORK / "out").iterdir()):
        pages = {p.stem: json.loads(p.read_text()) for p in folder.glob("*.json")}
        pages = {number: page for number, page in pages.items() if number in truth}
        scores = [score(truth[number], page["text"]) for number, page in pages.items()]

        def mean(key):
            return statistics.mean(s[key] for s in scores if s[key] is not None)

        median = statistics.median(s["cer"] for s in scores)
        seconds = statistics.mean(page["seconds"] for page in pages.values())
        memory = max(page["peak_mb"] for page in pages.values())
        print(
            f"{folder.name} | {len(pages)} | {mean('cer'):.3f} | {median:.3f} | "
            f"{mean('wer'):.3f} | {mean('words'):.3f} | {mean('numbers'):.3f} | "
            f"{seconds:.1f} | {memory}"
        )
        if folder.name == ENGINE and (
            len(pages) != len(truth)
            or mean("cer") > WORST_CER
            or mean("numbers") < LEAST_NUMBERS
        ):
            raise SystemExit(f"{ENGINE} is worse than before or has not read all pages")
