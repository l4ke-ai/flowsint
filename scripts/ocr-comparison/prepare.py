"""Downloads the pages and their reference texts to work/."""

import io
import json
from pathlib import Path

import pyarrow.parquet as parquet
from huggingface_hub import snapshot_download
from PIL import Image

WORK = Path(__file__).parent / "work"
DATASET = "MTSAIR/MWS-Vision-Bench"
REVISION = "8f9e77a4b329b930698e94874b98f482ff00192d"
# The question asks only for a part of the page, so the reference is not its whole text
PARTIAL = set(
    "0008 0012 0016 0044 0051 0238 0250 0254 0262 0275 0361 0381 0390 0394 0408".split()
)

pages = WORK / "pages"
pages.mkdir(parents=True, exist_ok=True)
data = snapshot_download(
    DATASET, repo_type="dataset", revision=REVISION, local_dir=WORK / "data"
)
truth = {}
for file in sorted(Path(data).glob("data/*.parquet")):
    for row in parquet.read_table(file).to_pylist():
        number = f"{int(row['id']):04d}"
        if row["type"] != "full-page OCR ru" or row["dataset_name"] != "business":
            continue
        if number in PARTIAL:
            continue
        image = Image.open(io.BytesIO(row["image"]["bytes"])).convert("RGB")
        image.save(pages / f"{number}.png")
        truth[number] = row["answers"][0]
(WORK / "truth.json").write_text(json.dumps(truth, ensure_ascii=False))
print(len(truth), "pages")
