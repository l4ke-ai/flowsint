# File metadata enricher (`file_to_metadata`)

Reads what is written inside a photo, video, PDF or office file with a local
[ExifTool](https://exiftool.org). The file is only read and goes nowhere. ExifTool is
in the image of the API and of the worker.

## How to use it

1. Add a `File` node and press "Загрузить файл" in its form.
2. Launch "Метаданные файла" on it.

## Uploaded files

- They are kept in the volume `files_prod`, a directory for each sketch
  (`FLOWSINT_FILES_DIR`, `/data/files` by default; set it to a writable directory if the API
  runs without Docker). Up to 100 MB each. Include the volume in your backup.
- An enricher reads the files of its own sketch only.
- They are removed together with the sketch. Deleting only the node leaves the file.
- An exported sketch does not contain them.

A file may also be read without uploading: put it in the input directory of the
[passport enricher](./ru-passport-enricher.md#running-the-service) (`RUDOCS_INPUT_DIR`), readable
for uid 1001, and add a `File` node with the same name.

## What it adds

| Where | What |
| --- | --- |
| The same `File` | type, size, SHA256, dates, author, last editor, program, camera, time of shooting; `metadata` holds the original names and values |
| `Location`, `HAS_COORDINATES` | the coordinates, if the file has them |
| `Device`, `MADE_WITH` | the camera, only if its serial number is known: two photos of one camera then meet in the graph |

- Fields the user has filled in are kept.
- If the node has a SHA256 and the file found by its name has another one, nothing is read.
- A second launch updates the same nodes.

## What to keep in mind

- **Metadata can be forged or erased.** It shows what is written in the file, not that it is true.
- The author is a value from the file, not a confirmed owner, so no person is created.
- A date has a time zone only if the file names it. The dates of the file system are left
  out: copying has already changed them.
- `0, 0` is not a place: cameras without a signal write it.
- Messengers and social networks usually remove metadata from photos.

Limits: 500 MB in the input directory, 60 seconds, 300 values of 500 characters.

## Tests

`tests/enrichers/test_file_to_metadata.py` uses output recorded from ExifTool 13.25 on
invented files. The tests with the real program are skipped where it is not installed.
