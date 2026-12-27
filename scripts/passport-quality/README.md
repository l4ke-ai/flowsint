# Проверка чтения паспортов

Прогоняет `file_to_ru_passport` на 100 придуманных паспортах и считает, сколько полей прочитано верно. Результаты:
[docs/ru-passport-enricher.md](../../docs/ru-passport-enricher.md#quality).

Документы из набора [MIDV-2020](https://arxiv.org/abs/2107.00396) (Smart Engines), лицензия
[CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/). Людей с этих паспортов не существует, лица созданы
[Generated Photos](https://generated.photos/). В репозитории набора нет, его нужно скачать:

```bash
mkdir -p work && cd work
for name in templates scan_upright photo; do   # 0,9, 1,1 и 4 ГБ
  curl -O "ftp://smartengines.com/midv-2020/dataset/$name.tar"
done
curl ftp://smartengines.com/midv-2020/md5.txt | grep -E ' (templates|scan_upright|photo).tar' | md5sum -c
only="annotations/rus_internalpassport.json images/rus_internalpassport"
tar xf templates.tar --one-top-level=templates $only
tar xf scan_upright.tar --one-top-level=scan $only
tar xf photo.tar --one-top-level=photo $only
```

Нужен работающий [сервис RussianDocsOCR](../../docs/ru-passport-enricher.md#running-the-service). Из корня репозитория:

```bash
export AUTH_SECRET=check REDIS_URL=redis://127.0.0.1:6379/0
export RUDOCS_URL=http://127.0.0.1:8002 RUDOCS_API_KEY=<ключ сервиса>
uv run --package flowsint-enrichers python scripts/passport-quality/run.py scripts/passport-quality/work scan
```

Вместо `scan` можно указать `templates` или `photo`. Сто документов занимают около 4 минут на процессоре. Ответы
сервиса сохраняются в `work/answers`: прерванный запуск продолжается, а для новой версии сервиса папку нужно удалить.

`--least 0.9` завершает запуск ошибкой, если какое-то поле прочитано верно реже, чем в 90% документов.
`--ignore number` не учитывает при этом номер.
