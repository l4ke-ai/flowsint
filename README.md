<div align="center">

<h1><img src="./flowsint-app/public/logo-wordmark.svg" alt="Flowsint" width="360"></h1>

**L4KE.AI** · [Организация](https://github.com/l4ke-ai) · [Задачи](https://github.com/l4ke-ai/flowsint/issues) · [Pull requests](https://github.com/l4ke-ai/flowsint/pulls) · [CI](https://github.com/l4ke-ai/flowsint/actions)

`OSINT` · `Граф связей` · `Self-hosted`

**Показывает связи между людьми, компаниями, сайтами и адресами на одном графе.**
Вы добавляете то, что знаете, обогатители находят остальное в открытых источниках.

[![Tests](https://github.com/l4ke-ai/flowsint/actions/workflows/tests.yml/badge.svg)](https://github.com/l4ke-ai/flowsint/actions/workflows/tests.yml) [![Lint & Typecheck](https://github.com/l4ke-ai/flowsint/actions/workflows/lint.yml/badge.svg)](https://github.com/l4ke-ai/flowsint/actions/workflows/lint.yml) ![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white) ![React](https://img.shields.io/badge/react-19-61DAFB?logo=react&logoColor=black) ![Neo4j](https://img.shields.io/badge/neo4j-5.26-4581C3?logo=neo4j&logoColor=white) [![License](https://img.shields.io/badge/license-Apache--2.0-16A34A)](./LICENSE)

<img src="./docs/images/graph.png" alt="Граф связей во Flowsint: компания, её сайт, адреса и судебное дело" width="900">

<sub>Все имена, адреса и дела на снимке вымышлены.</sub>

</div>

| Что известно | Что можно найти |
| --- | --- |
| 🌐 Домен | поддомены, IP-адреса, WHOIS, сертификаты |
| 🏢 ИНН или ОГРН | карточка компании или ИП из ЕГРЮЛ и ЕГРИП |
| 👤 ФИО | возможные судебные дела на sudrf.ru |
| 💬 Имя пользователя | аккаунты в соцсетях |
| 📧 Email | Gravatar, домены, утечки |

> [!NOTE]
> Это русскоязычный форк [flowsint/flowsint](https://github.com/flowsint/flowsint) с обогатителями для российских источников. Проект на ранней стадии разработки.

## 🚀 Быстрый старт

### 1. Установите

Нужны [Docker](https://docs.docker.com/get-docker/) и Git, для Linux и macOS ещё Make.

<table>
<tr><th>Linux / macOS</th><th>Windows (cmd или PowerShell)</th></tr>
<tr><td>

```bash
git clone https://github.com/l4ke-ai/flowsint.git
cd flowsint
make prod
```

</td><td>

```bat
git clone https://github.com/l4ke-ai/flowsint.git
cd flowsint
copy .env.example .env
```

</td></tr>
</table>

**На Windows** откройте `.env` и заполните `AUTH_SECRET` и `MASTER_VAULT_KEY_V1`: команда для каждого значения указана в самом файле. Затем убедитесь, что Docker Desktop запущен, и выполните:

```bat
copy .env flowsint-api\.env
copy .env flowsint-core\.env
copy .env flowsint-app\.env
docker compose -f docker-compose.prod.yml up -d --build
```

Образы собираются из исходников, первый раз это занимает несколько минут.

### 2. Создайте аккаунт

Откройте [localhost:5173/register](http://localhost:5173/register). Учётных записей и паролей по умолчанию нет.

### 3. Постройте первый граф

1. Создайте дело и в нём граф.
2. Нажмите «Загрузить анкету Himera Search» и выберите PDF. Для разбора нужен [ключ OpenRouter](./docs/himera-import.md#openrouter-key). Анкеты нет? Нажмите «Добавить вручную» и введите, например, домен `example.com`.
3. Внизу графа панель «Что исследовать дальше» покажет находки. Выберите одну, нажмите «Обогатить» и запустите обогатитель.

Найденное появится на графе. Ход работы виден в консоли внизу экрана. Дальше поможет [учебник с картинками](./docs/tutorial/README.md).

> [!TIP]
> **Обновление:** `git pull`, затем снова `make prod` (на Windows последняя команда из шага 1). Данные сохраняются.

> [!WARNING]
> **Графы и ключи хранятся на вашем компьютере, но обогатители обращаются к внешним сервисам** и передают им то, что вы ищете: домен, email, имя. Перед запуском решите, можно ли раскрывать это значение.

## 🧩 Обогатители

Встроено 59 обогатителей. Больше половины работают без ключей, остальным нужен ключ внешнего сервиса. Ключи сохраняются в зашифрованном хранилище: раздел «Хранилище» в интерфейсе.

### Российские источники

| Обогатитель | Что делает | Что нужно |
| --- | --- | --- |
| [`identifier_to_egrul`](./docs/egrul-enricher.md) | находит компанию или ИП по ИНН, ОГРН, ОГРНИП | сервер `mcp-egrul` с выгрузкой ФНС |
| [`organization_to_egrul`](./docs/egrul-enricher.md) | находит компанию по названию, руководителя и учредителей | сервер `mcp-egrul` с выгрузкой ФНС |
| [`individual_to_court_cases`](./docs/court-cases-enricher.md) | ищет судебные дела по ФИО | сервер `sudrf-mcp`, доступ по запросу |
| [`individual_to_opensanctions`, `organization_to_opensanctions`](./docs/opensanctions-enricher.md) | ищут записи о санкциях и должностях, которые могут относиться к человеку или компании | свой сервер `yente` или ключ OpenSanctions |
| [`file_to_ru_passport`](./docs/ru-passport-enricher.md) | читает ФИО, дату рождения и номер со скана паспорта РФ | локальный сервис OCR |
| [`file_to_himera_report`](./docs/himera-import.md) | разбирает PDF-отчёт Himera Search: люди, контакты, записи | ключ OpenRouter |

### Файлы

| Обогатитель | Что делает | Что нужно |
| --- | --- | --- |
| [`file_to_metadata`](./docs/file-metadata-enricher.md) | читает даты, автора, камеру и координаты, записанные внутри фото, видео, PDF и офисных файлов | ничего: файл загружается в интерфейсе и остаётся у вас |
| [`file_to_text`](./docs/file-text-enricher.md) | достаёт текст из PDF, скана или фото, на русском и английском | ничего: файл загружается в интерфейсе |

### Что запустить дальше

Кнопка **«Что дальше?»** в карточке узла советует до трёх обогатителей. Их выбирает языковая модель, например DeepSeek, по типу узла, связям и истории ваших запусков. Имена, адреса и другие значения в модель не отправляются. Без модели совет дают правила. [Как настроить](./docs/next-steps.md).

### Все остальные

🔑 — без ключа не запустится.

<details>
<summary><b>🌐 Домены</b> · 11</summary>

| Обогатитель | Что находит | Ключ |
| --- | --- | --- |
| `domain_to_ip` | IP-адреса домена | — |
| `domain_to_dns` | записи A и AAAA через dnsx | — |
| `domain_to_subdomains` | поддомены | — |
| `domain_to_root_domain` | корневой домен | — |
| `domain_to_website` | сайт на домене | — |
| `domain_to_tls` | сведения о TLS | — |
| `domain_to_whois` | данные WHOIS | — |
| `domain_to_whois_history` | история WHOIS | 🔑 WhoisXML |
| `domain_to_history` | прежние владельцы домена | 🔑 Whoxy |
| `domain_to_asn` | ASN домена | 🔑 ProjectDiscovery |
| `domain_to_dehashed` | утечки по домену | 🔑 DeHashed |

</details>

<details>
<summary><b>📡 IP, ASN и подсети</b> · 8</summary>

| Обогатитель | Что находит | Ключ |
| --- | --- | --- |
| `ip_to_infos` | геолокация и провайдер | — |
| `ip_to_domain` | домены по PTR-записям | — |
| `ip_to_ports` | открытые порты | — |
| `ip_to_asn` | ASN адреса | 🔑 ProjectDiscovery |
| `ip_to_fraudscore` | оценка риска мошенничества | 🔑 Scamalytics |
| `ip_to_intelligence` | утечки по IP | 🔑 DeHashed |
| `asn_to_cidrs` | подсети ASN | 🔑 ProjectDiscovery |
| `cidr_to_ips` | адреса подсети | — |

</details>

<details>
<summary><b>🖥️ Сайты</b> · 7</summary>

| Обогатитель | Что находит | Ключ |
| --- | --- | --- |
| `website_to_crawler` | email и телефоны на страницах | — |
| `website_to_links` | ссылки и домены | — |
| `website_to_text` | текст страницы | — |
| `website_to_archive` | [копии страницы в Wayback Machine](./docs/web-archive-enricher.md): даты и ссылки | — |
| `website_to_video` | [видео YouTube](./docs/video-enricher.md): канал, описание, дата, комментарии | — |
| [`username_to_instagram`](./docs/instagram-enricher.md) | читает публичный профиль Instagram и последние публикации | — |
| `website_to_domain` | домен сайта | — |
| `website_to_webtrackers` | трекеры и счётчики | — |
| `tech_detect` | технологии сайта | — |
| `website_to_subdomains` | поддомены сайта | 🔑 C99 |

</details>

<details>
<summary><b>👤 Люди, email, телефоны и соцсети</b> · 15</summary>

| Обогатитель | Что находит | Ключ |
| --- | --- | --- |
| `username_to_socials_maigret` | аккаунты через Maigret | — |
| `username_to_socials_sherlock` | аккаунты через Sherlock | — |
| `username_to_device_hudsonrock` | заражённые устройства по имени пользователя | — |
| `username_to_dehashed` | утечки по имени пользователя | 🔑 DeHashed |
| `email_to_gravatar` | профиль Gravatar | — |
| `email_to_username` | имя пользователя из адреса | — |
| `email_to_domain` | домен адреса | — |
| `email_to_device_hudsonrock` | заражённые устройства по email | — |
| `email_to_domains` | домены, зарегистрированные на email | 🔑 Whoxy |
| `email_to_breaches` | утечки по email | 🔑 Have I Been Pwned |
| `email_to_intelligence` | утечки по email | 🔑 DeHashed |
| `phone_to_device_hudsonrock` | заражённые устройства по номеру | — |
| `phone_to_carrier` | оператор связи | 🔑 Veriphone |
| `individual_to_domains` | домены, зарегистрированные на человека | 🔑 Whoxy |
| `individual_to_organization` | компании человека, только Франция | — |

</details>

<details>
<summary><b>🏢 Организации и криптовалюты</b> · 5</summary>

| Обогатитель | Что находит | Ключ |
| --- | --- | --- |
| `org_to_infos` | сведения о компании, только Франция | — |
| `org_to_domains` | домены компании | 🔑 Whoxy |
| `org_to_asn` | ASN компании | 🔑 ProjectDiscovery |
| `cryptowallet_to_transactions` | транзакции кошелька Ethereum | 🔑 Etherscan |
| `cryptowallet_to_nfts` | NFT кошелька | 🔑 Etherscan |

</details>

> [!TIP]
> **Своего источника нет в списке?** Опишите его шаблоном в интерфейсе, подключите рабочий процесс n8n через `n8n_connector` или [напишите внешний пакет](./docs/external-enrichers.md).

Поиск поддоменов через subfinder, сканирование портов, определение технологий, TLS и ASN запускают инструменты в контейнерах. По умолчанию доступ к Docker выключен: [как включить и чем это опасно](./docs/deployment.md#инструменты-в-docker-необязательно).

## 🔍 Как это работает

![Схема: браузер, приложение, API, очередь, обогатители и базы данных](./docs/images/architecture.svg)

1. Вы запускаете обогатитель, API ставит задачу в очередь Redis.
2. Celery забирает её и обращается к источнику.
3. Найденные узлы и связи записываются в Neo4j и сразу появляются на графе. Повторный запуск не создаёт копии узлов с тем же ключом.
4. Если источник не ответил, запуск завершается ошибкой или предупреждением, а не молчаливым «ничего не найдено».

<details>
<summary><b>Из чего состоит проект</b></summary>

| Модуль | Что внутри |
| --- | --- |
| [`flowsint-app`](./flowsint-app) | интерфейс на React |
| [`flowsint-api`](./flowsint-api) | сервер FastAPI: REST API, вход, поток событий |
| [`flowsint-core`](./flowsint-core) | базы данных, хранилище ключей, задачи Celery, базовый класс обогатителя |
| [`flowsint-himera`](./flowsint-himera) | разбор отчётов Himera Search |
| [`flowsint-enrichers`](./flowsint-enrichers) | обогатители и инструменты |
| [`flowsint-types`](./flowsint-types) | типы узлов: домен, человек, организация и другие |

</details>

## 📚 Документация

| Документ | О чём |
| --- | --- |
| 🎓 [Учебник с картинками](./docs/tutorial/README.md) | от анкеты Himera Search до готового графа на выдуманных данных |
| 🖥️ [Развёртывание на сервере](./docs/deployment.md) | доступ из сети, секреты, HTTPS, инструменты в Docker |
| 🔁 [Повторяющиеся узлы](./docs/duplicate-nodes.md) | как найти и объединить |
| 💡 [Что дальше?](./docs/next-steps.md) | советы, какой обогатитель запустить |
| 🤖 [Локальная языковая модель](./docs/local-llm.md) | чат через Ollama, без облака |
| 📄 [Импорт отчётов Himera](./docs/himera-import.md) | как PDF превращается в граф |
| 🔌 [Серверы MCP](./docs/mcp-servers.md) | подключение ЕГРЮЛ, судов и других источников |
| 🧩 [Внешние обогатители](./docs/external-enrichers.md) | как написать и подключить свой пакет |

## 🧰 Для разработчиков

```bash
make dev         # запуск из исходников с перезагрузкой, http://localhost:5173
make lint        # ruff, prettier, eslint
make typecheck   # mypy на изменённых файлах
make test        # тесты всех Python-пакетов
```

На Windows без Make: `docker compose -f docker-compose.dev.yml up -d --build` (сначала создайте файлы `.env`, как в быстром старте).

Что запускать перед коммитом и как оформлять изменения: [CONTRIBUTING.md](./CONTRIBUTING.md). Тесты используют только вымышленные данные.

## ⚖️ Ответственное использование

Flowsint создан **только для законных и этичных расследований**: журналистики, кибербезопасности, борьбы с мошенничеством, проверки контрагентов.

> [!CAUTION]
> **Нельзя использовать** для слежки, доксинга, травли, несанкционированного доступа, политических манипуляций и дезинформации, нарушения законов о защите частной жизни. Совпадение имени не доказывает, что это тот же человек: проверяйте найденное вручную.

Полные правила: [ETHICS.md](./ETHICS.md) ([перевод на русский](./ETHICS.ru.md)).

## ❤️ Исходный проект

Flowsint создан командой [flowsint/flowsint](https://github.com/flowsint/flowsint) и распространяется по лицензии [Apache-2.0](./LICENSE). Поддержать автора:

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20a%20coffee-support-FFDD00?logo=buy-me-a-coffee&logoColor=black)](https://www.buymeacoffee.com/dextmorgn) [![Ko-fi](https://img.shields.io/badge/Ko--fi-support-F16061?logo=ko-fi&logoColor=white)](https://ko-fi.com/P5P01W3GPJ) [![Discord](https://img.shields.io/badge/Discord-Join%20Server-5865F2?logo=discord&logoColor=white)](https://discord.gg/aST9HMQr)
