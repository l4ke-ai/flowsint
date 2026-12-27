"""Reads the passports of MIDV-2020 with file_to_ru_passport's own code and counts right fields."""

import argparse
import json
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from flowsint_enrichers.file.to_ru_passport import PassportScanError, parse_passport

CODE = "rus_internalpassport"
FIELDS = ("surname", "name", "patronymic", "birth_date", "gender", "number")


def expected(regions):
    """The markup of MIDV-2020 in the form of the enricher's result."""
    raw = {
        r["region_attributes"]["field_name"]: r["region_attributes"].get("value", "")
        for r in regions
    }
    day, month, year = raw["birth_date"].split(".")
    return {
        "surname": raw["surname"],
        "name": raw["name"],
        "patronymic": raw["patronymic"],
        "birth_date": f"{year}-{month}-{day}",
        "gender": "male" if raw["gender"].startswith("МУЖ") else "female",
        "number": re.sub(r"\D", "", raw["number"]),
    }


def actual(payload, min_confidence):
    try:
        parsed = parse_passport(payload, min_confidence)
    except PassportScanError:
        return {}
    person, identifier = parsed.individual, parsed.identifier
    return {
        "surname": person and person.last_name,
        "name": person and person.first_name,
        "patronymic": person and person.middle_name,
        "birth_date": person and person.birth_date,
        "gender": person and person.gender,
        "number": identifier and identifier.value,
    }


def same(a, b):
    def plain(text):
        return " ".join(text.upper().replace("Ё", "Е").split())

    return plain(a) == plain(b)


def score(truth, results):
    """For each field: right, wrong, missing."""
    counts = {field: Counter() for field in FIELDS}
    for number, fields in truth.items():
        for field in FIELDS:
            value = results[number].get(field)
            verdict = (
                "missing"
                if not value
                else "right"
                if same(value, fields[field])
                else "wrong"
            )
            counts[field][verdict] += 1
    return counts


def check():
    """The score itself, on an invented passport."""
    good = dict(zip(FIELDS, ("ЁЛКИН", "ИВАН", "", "1990-01-02", "male", "4500123456")))
    truth = {"0": good, "1": good}
    bad = {**good, "surname": "Елкин", "number": "4500123457", "gender": None}
    counts = score(truth, {"0": bad, "1": {}})
    assert counts["surname"] == {"right": 1, "missing": 1}
    assert counts["number"] == {"wrong": 1, "missing": 1}
    assert counts["gender"] == {"missing": 2}


def recognize(client, folder, image):
    """The answer of the service, kept so that an interrupted run goes on."""
    kept = folder / f"{image.stem}.json"
    if kept.exists():
        return json.loads(kept.read_text())
    started = time.monotonic()
    response = client.post(
        "/api/v1/recognize", files={"file": (image.name, image.read_bytes())}
    )
    response.raise_for_status()
    answer = {"seconds": time.monotonic() - started, "payload": response.json()}
    kept.write_text(json.dumps(answer, ensure_ascii=False))
    return answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="folder with the unpacked archives")
    parser.add_argument("kind", help="its subfolder: templates, scan or photo")
    parser.add_argument(
        "--work", type=Path, default=Path(__file__).parent / "work/answers"
    )
    parser.add_argument("--min-confidence", type=float, default=0.6)
    parser.add_argument("--limit", type=int, help="only the first images")
    parser.add_argument(
        "--least", type=float, help="fail when a smaller share of a field is right"
    )
    parser.add_argument("--ignore", nargs="*", default=[], choices=FIELDS)
    args = parser.parse_args()
    check()

    # Only the templates have the values. The same number is the same document.
    markup = json.loads((args.data / f"templates/annotations/{CODE}.json").read_text())
    truth = {
        Path(image["filename"]).stem: expected(image["regions"])
        for image in markup["_via_img_metadata"].values()
    }
    images = sorted((args.data / args.kind / f"images/{CODE}").glob("*.jpg"))[
        : args.limit
    ]
    truth = {image.stem: truth[image.stem] for image in images}
    folder = args.work / args.kind
    folder.mkdir(parents=True, exist_ok=True)
    with (
        httpx.Client(
            base_url=os.environ.get("RUDOCS_URL", "http://127.0.0.1:8002"),
            headers={"X-API-Key": os.environ.get("RUDOCS_API_KEY", "")},
            timeout=120,
            trust_env=False,
        ) as client,
        ThreadPoolExecutor(2) as pool,
    ):
        answers = dict(
            zip(truth, pool.map(lambda i: recognize(client, folder, i), images))
        )
    results = {
        number: actual(answer["payload"], args.min_confidence)
        for number, answer in answers.items()
    }
    counts = score(truth, results)
    total = len(truth)
    print(
        f"{args.kind}: {total} images, {sum(not r for r in results.values())} not taken for a passport"
    )
    print("field | right | wrong | missing")
    for field, count in counts.items():
        print(
            f"{field} | "
            + " | ".join(
                f"{count[k] / total:.2f}" for k in ("right", "wrong", "missing")
            )
        )
    confused = Counter(
        (a, b)
        for n in truth
        if len(read := results[n].get("number") or "") == 10
        for a, b in zip(truth[n]["number"], read)
        if a != b
    )
    print(
        "digits read wrong:",
        ", ".join(f"{a} as {b}: {k}" for (a, b), k in confused.most_common(5)),
    )
    whole = sum(
        all(same(results[n].get(f) or "", truth[n][f]) for f in FIELDS) for n in truth
    )
    print(f"all six right | {whole / total:.2f}")
    checked = [c for field, c in counts.items() if field not in args.ignore]
    if args.least and any(c["right"] / total < args.least for c in checked):
        raise SystemExit("a field is read worse than allowed")
