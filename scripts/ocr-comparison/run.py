"""Reads all pages with one engine: python run.py tesseract|rapidocr|easyocr"""

import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path

THREADS = 3
for name in ("OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "MKL_NUM_THREADS"):
    os.environ[name] = str(THREADS)
WORK = Path(__file__).parent / "work"


def in_reading_order(boxes):
    """Rows from top to bottom, each from left to right. Two columns get mixed."""
    items = []
    for corners, text in boxes:
        ys = [y for _, y in corners]
        height = max(ys) - min(ys)
        items.append((sum(ys) / 4, min(x for x, _ in corners), height, text))
    rows = []
    for y, x, height, text in sorted(items):
        if rows and abs(rows[-1][0] - y) < 0.5 * min(height, rows[-1][1]):
            rows[-1][2].append((x, text))
        else:
            rows.append((y, height, [(x, text)]))
    return "\n".join(" ".join(text for _, text in sorted(row[2])) for row in rows)


def tesseract():
    def read(path):
        command = ["tesseract", path, "-", "-l", "rus+eng", "--psm", "1"]
        return subprocess.run(
            command, capture_output=True, text=True, check=True
        ).stdout

    return read


def rapidocr():
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    engine = RapidOCR(
        params={
            "Det.ocr_version": OCRVersion.PPOCRV5,
            "Det.model_type": ModelType.MOBILE,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.model_type": ModelType.MOBILE,
            "Rec.lang_type": LangRec.ESLAV,
            "EngineConfig.onnxruntime.intra_op_num_threads": THREADS,
        }
    )

    def read(path):
        found = engine(path)
        if found.txts is None:
            return ""
        boxes = [box.tolist() for box in found.boxes]
        return in_reading_order(zip(boxes, found.txts))

    return read


def easyocr():
    import easyocr
    import torch

    torch.set_num_threads(THREADS)
    engine = easyocr.Reader(["ru", "en"], gpu=False, verbose=False)
    return lambda path: in_reading_order(
        (box, text) for box, text, _ in engine.readtext(path)
    )


name = sys.argv[1]
read = {"tesseract": tesseract, "rapidocr": rapidocr, "easyocr": easyocr}[name]()
out = WORK / "out" / name
out.mkdir(parents=True, exist_ok=True)
process = resource.RUSAGE_CHILDREN if name == "tesseract" else resource.RUSAGE_SELF
for page in sorted((WORK / "pages").glob("*.png")):
    result = out / f"{page.stem}.json"
    if result.exists():
        continue
    started = time.time()
    try:
        text, error = read(str(page)), None
    except Exception as problem:
        text, error = "", f"{type(problem).__name__}: {problem}"
    answer = {
        "text": text,
        "error": error,
        "seconds": time.time() - started,
        "peak_mb": resource.getrusage(process).ru_maxrss // 1024,
    }
    result.write_text(json.dumps(answer, ensure_ascii=False))
print(name, "done")
