# Сравнение OCR

Скрипты к [отчёту](../../docs/ocr-comparison.md). Нужны `uv`, `tesseract` с языками `rus` и `eng` и около 2 ГБ места.
Запускайте из этой папки, результат будет в `work/`.

```bash
uv run --with pyarrow --with pillow --with huggingface_hub prepare.py
uv run --with rapidocr==3.10.1 --with onnxruntime run.py rapidocr
uv run --with easyocr==1.7.2 run.py easyocr
uv run run.py tesseract
uv run --with rapidfuzz score.py
```

Перед сменой версии или настроек Tesseract запустите `run.py tesseract` и `score.py` ещё раз. `score.py` закончится
ошибкой, если Tesseract стал читать хуже: CER больше 0.13 или найдено меньше 73% чисел.

`run.py` можно прервать и запустить снова: готовые страницы он пропускает. На 12 потоках процессора все страницы
заняли от 5 минут (Tesseract) до 20 (EasyOCR).

Страницы не лежат в репозитории, их скачивает `prepare.py`. Это набор
[MWS Vision Bench](https://huggingface.co/datasets/MTSAIR/MWS-Vision-Bench) компании MTS AI Research, лицензия
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Личные данные на страницах закрасили авторы набора.
