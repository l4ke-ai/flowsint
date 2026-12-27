# File metadata enricher (`file_to_metadata`)

Reads what is written inside a photo, video, PDF or office file with a local
[ExifTool](https://exiftool.org). The file is only read and goes nowhere. ExifTool is
in the image of the API and of the worker.

## How to use it

1. Copy the file to the input directory, the one of the
   [passport enricher](./ru-passport-enricher.md#running-the-service) (`RUDOCS_INPUT_DIR`,
   `/data/docs` in the container). It must be readable for uid 1001.
2. Add a `File` node with the same name.
3. Launch "Метаданные файла" on it.

## What it adds

| Where | What |
| --- | --- |
| The same `File` | type, size, SHA256, dates, author, last editor, program, camera, time of shooting; `metadata` holds the original names and values |
| `Location`, `HAS_COORDINATES` | the coordinates, if the file has them |
| `Device`, `MADE_WITH` | the camera, only if its serial number is known: two photos of one camera then meet in the graph |

- Fields the user has filled in are kept.
- If the node has a SHA256 and the file in the directory has another one, nothing is read.
- A second launch updates the same nodes.

## What to keep in mind

- **Metadata can be forged or erased.** It shows what is written in the file, not that it is true.
- The author is a value from the file, not a confirmed owner, so no person is created.
- A date has a time zone only if the file names it. The dates of the file system are left
  out: copying has already changed them.
- `0, 0` is not a place: cameras without a signal write it.
- Messengers and social networks usually remove metadata from photos.

Limits: 500 MB, 60 seconds, 300 values of 500 characters.

## Tests

`tests/enrichers/test_file_to_metadata.py` uses output recorded from ExifTool 13.25 on
invented files. The tests with the real program are skipped where it is not installed.
