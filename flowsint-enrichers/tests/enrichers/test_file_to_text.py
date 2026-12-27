"""FileToText on invented pages, with a Tesseract that answers what the test says.

The last tests need the real program and are skipped without it.
"""

import io
import shutil
import subprocess

import pypdfium2
import pytest
from PIL import Image, ImageDraw, ImageFont

from flowsint_core.core.enums import EventLevel
from flowsint_enrichers.file import to_text as mod
from flowsint_enrichers.file.to_text import FileToText
from flowsint_types.file import File
from tests.fakes import run_pipeline

SECRET = "Выдуманный Пётр Иванович"
OWN_TEXT = "Invented contract number 15 between nobody and no one, signed on paper."
COLUMNS = "level page_num block_num par_num line_num word_num left top width height conf text".split()


def table(*words):
    """(block, paragraph, line, confidence, word) as Tesseract prints them."""
    rows = [
        ["5", "1", block, paragraph, line, "1", "0", "0", "9", "9", confidence, word]
        for block, paragraph, line, confidence, word in words
    ]
    return "\n".join("\t".join(map(str, row)) for row in [COLUMNS, *rows]).encode()


GOOD = table((1, 1, 1, 90, "Договор"), (1, 1, 1, 96, "№15"))
EMPTY = table((1, 1, 1, -1, ""), (1, 1, 1, 95, " "))


def pdf(*texts):
    """Pages with this text of their own; a page without it is like a scan."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    kids = []
    for text in texts:
        stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET"
        number = len(objects) + 1
        kids.append(f"{number} 0 R")
        font = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 200] /Contents {number + 1} 0 R"
            f" /Resources << /Font << /F1 {font} >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        ]
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    body = "%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n"
    lines = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    return (
        f"{body}xref\n0 {size}\n0000000000 65535 f \n{lines}"
        f"trailer << /Size {size} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF"
    ).encode()


def picture(kind="PNG", pages=1, size=(60, 40), **options):
    content = io.BytesIO()
    # Every next page is a pixel wider
    images = [Image.new("RGB", (size[0] + n, size[1]), "white") for n in range(pages)]
    if pages > 1:
        options |= {"save_all": True, "append_images": images[1:]}
    images[0].save(content, kind, **options)
    return content.getvalue()


@pytest.fixture
def docs(tmp_path, monkeypatch):
    monkeypatch.setenv("RUDOCS_INPUT_DIR", str(tmp_path))

    def put(name, content):
        (tmp_path / name).write_bytes(content)
        return File(filename=name)

    return put


@pytest.fixture
def tesseract(monkeypatch):
    """The answers one after another; the last one repeats. Returns the pictures."""
    seen = []

    def answer(*answers):
        def run(command, input, **kwargs):
            seen.append(Image.open(io.BytesIO(input)))
            result = answers[min(len(seen), len(answers)) - 1]
            if isinstance(result, Exception):
                raise result
            code = result if isinstance(result, int) else 0
            return subprocess.CompletedProcess(command, code, result or b"", b"")

        monkeypatch.setattr(mod.subprocess, "run", run)
        return seen

    return answer


@pytest.fixture
def make(make_enricher):
    return lambda **params: make_enricher(FileToText, params=params)


@pytest.mark.asyncio
async def test_own_text_is_not_recognized_again(docs, tesseract, make, graph):
    seen = tesseract(GOOD)

    [document] = await run_pipeline(
        make(), docs("mixed.pdf", pdf(OWN_TEXT, "", "page 3"))
    )

    assert document.text == (
        f"[Страница 1]\n{OWN_TEXT}\n\n[Страница 2]\nДоговор №15"
        "\n\n[Страница 3]\nДоговор №15"
    )
    assert document.pages == [
        "1: текст из файла",
        "2: распознано, уверенность 93 из 100",
        "3: распознано, уверенность 93 из 100",
    ]
    assert document.page_count == 3
    assert document.ocr.startswith("Tesseract")
    # 200 dots per inch of a page of 600 by 200 points
    assert [image.size for image in seen] == [(1667, 556)] * 2
    assert [edge[1] for edge in graph.edges] == ["HAS_TEXT"]


@pytest.mark.asyncio
async def test_pdf_with_text_only(docs, tesseract, make):
    seen = tesseract(GOOD)

    [document] = await run_pipeline(make(), docs("text.pdf", pdf(OWN_TEXT)))

    assert (seen, document.ocr) == ([], None)


@pytest.mark.asyncio
async def test_short_own_text_stays_when_nothing_is_recognized(docs, tesseract, make):
    tesseract(EMPTY)

    [document] = await run_pipeline(make(), docs("short.pdf", pdf("page 3")))

    assert document.text == "[Страница 1]\npage 3"


@pytest.mark.asyncio
async def test_pages_of_a_tiff(docs, tesseract, make):
    seen = tesseract(GOOD, table((1, 1, 1, 80, "Второй")))

    [document] = await run_pipeline(make(), docs("scan.tiff", picture("TIFF", 2)))

    assert document.text == "[Страница 1]\nДоговор №15\n\n[Страница 2]\nВторой"
    assert [image.width for image in seen] == [60, 61]


@pytest.mark.asyncio
async def test_photo_is_turned_as_its_exif_says(docs, tesseract, make):
    seen = tesseract(GOOD)
    exif = Image.Exif()
    exif[0x0112] = 6

    await run_pipeline(make(), docs("photo.jpg", picture("JPEG", exif=exif)))

    assert seen[0].size == (40, 60)


def test_lines_and_paragraphs():
    page = mod.from_table(
        table(
            (1, 1, 1, 90, "а"),
            (1, 1, 1, 80, '"б'),
            (1, 1, 2, 70, "в"),
            (1, 2, 1, 60, "г"),
            (2, 1, 1, 50, "д"),
        ).decode()
    )

    assert page == mod.Page('а "б\nв\n\nг\n\nд', 70)


@pytest.mark.asyncio
async def test_same_file_is_the_same_node(docs, tesseract, make):
    tesseract(GOOD)
    [first] = await run_pipeline(make(), docs("a.png", picture()))
    [again] = await run_pipeline(make(), docs("a.png", picture()))
    [other] = await run_pipeline(make(), docs("a.png", picture(size=(61, 40))))

    assert first.nodeKey == again.nodeKey != other.nodeKey


@pytest.mark.asyncio
async def test_limit_of_pages(docs, tesseract, make, log_records):
    tesseract(GOOD)

    [document] = await run_pipeline(
        make(max_pages="2"), docs("long.pdf", pdf("", "", ""))
    )

    assert (document.page_count, len(document.pages)) == (3, 2)
    assert "only the first 2 pages of 3" in str(log_records)


@pytest.mark.asyncio
async def test_bad_page_does_not_stop_the_others(docs, tesseract, make, log_records):
    tesseract(GOOD, subprocess.TimeoutExpired("tesseract", 60), 1, GOOD)

    [document] = await run_pipeline(make(), docs("scan.pdf", pdf("", "", "", "")))

    assert [line[0] for line in document.pages] == ["1", "4"]
    assert "page 2 is not read: not finished in 60 seconds" in str(log_records)
    assert "page 3 is not read: Tesseract failed with code 1" in str(log_records)


@pytest.mark.asyncio
async def test_doubtful_page_is_reported(docs, tesseract, make, log_records):
    tesseract(table((1, 1, 1, 69, "Д0г0в0р")))

    await run_pipeline(make(), docs("dark.png", picture()))

    assert "page 1 is hard to read" in str(log_records)


@pytest.mark.asyncio
async def test_no_text(docs, tesseract, make, graph, log_records):
    tesseract(EMPTY)
    enricher = make()
    docs("blank.png", picture())

    assert await enricher.execute([{"filename": "blank.png"}]) == []

    assert enricher.outcome == EventLevel.COMPLETED
    assert "no text is found on page 1" in str(log_records)
    assert graph.nodes == []


@pytest.mark.asyncio
async def test_text_is_not_logged(docs, tesseract, make, log_records):
    tesseract(table((1, 1, 1, 10, SECRET)))

    [document] = await run_pipeline(make(), docs("a.png", picture()))

    assert SECRET in document.text
    assert SECRET not in str(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name, content, answer, reason",
    [
        ("a.pdf", b"%PDF-1.4 broken", GOOD, "the PDF is damaged"),
        ("a.png", b"broken", GOOD, "the picture is damaged"),
        ("a.png", picture()[:60], GOOD, "the picture is damaged"),
        ("a.txt", b"text", GOOD, "must be a"),
        ("a.png", picture(), FileNotFoundError(), "Tesseract is not installed"),
        ("a.png", picture(), 1, "Tesseract failed with code 1"),
        (
            "a.png",
            picture(),
            subprocess.TimeoutExpired("t", 60),
            "not finished in 60 seconds",
        ),
    ],
)
async def test_errors_fail_the_scan(
    docs, tesseract, make, name, content, answer, reason
):
    tesseract(answer)
    enricher = make()
    docs(name, content)

    await enricher.execute([{"filename": name}])

    assert enricher.outcome == EventLevel.FAILED
    assert reason in enricher.errors[0]


@pytest.mark.asyncio
async def test_password(docs, make, monkeypatch):
    def refuse(path):
        raise pypdfium2.PdfiumError(
            "Failed to load document (PDFium: Incorrect password error)."
        )

    monkeypatch.setattr(mod.pypdfium2, "PdfDocument", refuse)
    enricher = make()
    docs("locked.pdf", pdf(""))

    await enricher.execute([{"filename": "locked.pdf"}])

    assert "needs a password" in enricher.errors[0]


@pytest.mark.asyncio
async def test_huge_page_is_not_drawn(docs, tesseract, make, monkeypatch):
    seen = tesseract(GOOD)
    monkeypatch.setattr(mod, "MAX_PIXELS", 2000)
    for name, content in (("a.pdf", pdf("")), ("a.png", picture())):
        enricher = make()
        docs(name, content)
        await enricher.execute([{"filename": name}])
        assert "too large" in enricher.errors[0]

    assert seen == []


@pytest.mark.asyncio
async def test_file_outside_of_the_directory(docs, tesseract, make, tmp_path):
    seen = tesseract(GOOD)
    outside = tmp_path.parent / "outside.png"
    outside.write_bytes(picture())
    enricher = make()

    await enricher.execute([{"filename": "a.png", "path": str(outside)}])

    assert "outside the allowed input directory" in enricher.errors[0]
    assert seen == []


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["-1", "101"])
async def test_limit_is_checked(docs, make, value):
    enricher = make(max_pages=value)
    docs("a.png", picture())

    await enricher.execute([{"filename": "a.png"}])

    assert "from 1 to 100" in enricher.errors[0]


def real_tesseract():
    """A Cyrillic font, if there is Tesseract with Russian too."""
    if not shutil.which("tesseract") or not shutil.which("fc-match"):
        return None
    languages = subprocess.run(["tesseract", "--list-langs"], capture_output=True)
    command = ["fc-match", "-f", "%{file}", "DejaVu Sans:lang=ru"]
    font = subprocess.run(command, capture_output=True, text=True).stdout
    return font if b"rus" in languages.stdout and "DejaVu" in font else None


@pytest.mark.skipif(not real_tesseract(), reason="needs Tesseract with Russian")
@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_real_tesseract(angle):
    """Every word and number of a clean page, however the page is turned."""
    # With three lines Tesseract does not notice that the page is upside down
    lines = ["Договор № 15 от 01.02.2025", SECRET, "ИНН 500100732259"] * 4
    font = ImageFont.truetype(real_tesseract(), 28)
    image = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(image).multiline_text(
        (120, 150), "\n".join(lines), "black", font, spacing=24
    )

    page = mod.recognize(image.rotate(angle, expand=True))

    assert [line for line in page.text.split("\n") if line] == lines
    assert page.confidence > mod.LOW_CONFIDENCE
