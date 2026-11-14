# VK enrichers

Three enrichers add public VKontakte data to an existing Flowsint sketch through
the official VK API (`https://api.vk.com/method/`). They run from the standard
enricher menu of a node; there is no separate VK page.

| Enricher              | Input           | Output                 | VK methods                              | Token                         |
|-----------------------|-----------------|------------------------|-----------------------------------------|-------------------------------|
| `socialaccount_to_vk` | `SocialAccount` | same `SocialAccount`   | `users.get`                             | `VK_ACCESS_TOKEN` (service)   |
| `username_to_vk`      | `Username`      | `SocialAccount`        | `utils.resolveScreenName`, `users.get`  | `VK_ACCESS_TOKEN` (service)   |
| `individual_to_vk`    | `Individual`    | `SocialAccount` (list) | `users.search`                          | `VK_USER_TOKEN` (user)        |

Code: `flowsint-enrichers/src/flowsint_enrichers/social/` (`vk_client.py`,
`vk_base.py`, `to_vk.py`).

No cookies, passwords, private endpoints, HTML scraping or browser emulation are
used. A CAPTCHA request (error 14) stops the run; it is never solved or retried.

## 1. Setup

### Service key (`VK_ACCESS_TOKEN`)

1. Create an application in the VK developer console (dev.vk.com / VK ID, the
   account owner's own app).
2. Copy its **service access key** (Сервисный ключ доступа) from the app settings.
3. In Flowsint open **Vault** and add a key named `VK_ACCESS_TOKEN`, or set the
   environment variable `VK_ACCESS_TOKEN` for the API and Celery containers.
   The Vault value wins over the environment.

### User token (`VK_USER_TOKEN`, only for `individual_to_vk`)

`users.search` does not accept a service key: VK answers error 28
"Application authorization failed: method is unavailable with service token".
It needs a token issued to a VK user who authorized your app through the
official VK ID OAuth flow (see https://dev.vk.ru/ru/api/access-token/getting-started).
Store it in the Vault as `VK_USER_TOKEN` (or the environment variable of the same
name). Without it `individual_to_vk` logs that search is unavailable and returns
nothing; it never falls back to scraping.

### API version and language

`VK_API_VERSION` (environment), default `5.199`. `VK_API_LANG`, default `ru`:
without it VK answers in English (cities and names in Latin script), which also
breaks the name comparison of `individual_to_vk` against Cyrillic Himera data.

### VK through a VPN (`VK_PROXY`)

If VK must be reached from a Russian IP, set `VK_PROXY` to an HTTP proxy URL.
Only VK API calls use it; every other enricher keeps its direct connection.

`docker-compose.vk-proxy.yml` provides such a proxy from a WireGuard (wg-quick)
config: `docker/vk-proxy` runs [wireproxy](https://github.com/windtf/wireproxy)
v1.1.3 (tarball sha256-pinned), a userspace WireGuard client, so the host needs
no root, kernel module or routing change. The config with its private key is
mounted read-only and never enters the image or the repository.

```
chmod 600 /path/to/wg.conf
VK_WG_CONFIG=/path/to/wg.conf docker compose \
  -f docker-compose.prod.yml -f docker-compose.vk-proxy.yml up -d --build
```

The container runs without capabilities as uid 1000 (`VK_PROXY_USER`, use `0`
for a root-owned config). It also listens on `127.0.0.1:8118` for checks:
`curl -x http://127.0.0.1:8118 https://ipinfo.io/json` must show the VPN exit.
Do not keep the same WireGuard key active in another client at the same time.

### Checking what your tokens can do

```
cd flowsint-enrichers
VK_ACCESS_TOKEN=... [VK_USER_TOKEN=...] uv run python scripts/vk_api_diagnostics.py [profile]
```

The script calls `users.get`, `utils.resolveScreenName` and `users.search` with
each token and prints only OK / error code and the names of the returned fields.
It does not touch Neo4j.

## 2. Method availability

| Method                    | Service key | User token | Notes                                   |
|---------------------------|-------------|------------|-----------------------------------------|
| `users.get`               | yes         | yes        | accepts numeric ids and screen names    |
| `utils.resolveScreenName` | yes         | yes        | `[]` for a free name                    |
| `users.search`            | **no** (28) | yes        | not checked live for a brand-new app    |

Verified live on 2026-11-14 with the service key of a new, unmoderated VK Mini
App (dev.vk.com), API 5.199: `users.get` and `utils.resolveScreenName` work,
`users.search` returns error 28 "method is unavailable with service token".
The user-token column is not verified live yet. Creating an app through the
VK ID business cabinet needs a confirmed business profile (INN of an active
company or sole trader); a Mini App on dev.vk.com did not.

Requested profile fields: `screen_name, photo_200, city, bdate, status`
(`is_closed` and `deactivated` are returned by default). Closed profiles return
only the name, avatar and flags; nothing hidden is guessed or reconstructed.

Rate limits: about 3 requests per second per token. The client spaces calls by
0.34 s and retries errors 6, 9, 10, 29, HTTP 429/5xx and network errors up to 3
times with exponential backoff (1 s, 2 s). Errors 5 (authorization) and 14
(CAPTCHA) stop the whole run, 27/28/1051 mean "method not available for this
token type", 15/30 access denied, 18/113 not found. Error 1051 is handled as
"method unavailable" by request; its exact meaning was not found in public
sources. The token is sent in the POST body and never logged.

## 3. Running the enrichers

- **VK profile from Himera**: select the `SocialAccount` (e.g. `https://vk.com/id123`
  imported from a Himera report) and run `socialaccount_to_vk`. Accepted:
  `https://vk.com/id123`, `vk.com/id123`, `https://vk.com/name`, `vk.ru`,
  `m.vk.com`, a numeric id in `username`, or a stored `vk_id`. Accounts of other
  platforms are skipped.
- **Nickname**: select a `Username` and run `username_to_vk`. The name is resolved
  as a VK short name; only user pages count (groups/apps are ignored). A free name
  is not an error.
- **Person**: select an `Individual` and run `individual_to_vk` (needs
  `VK_USER_TOKEN`). The query is first + last name; a patronymic is dropped
  because VK has none. At most 10 candidates.

## 4. What is written to the graph

```plantuml
@startuml
object Individual
object Username
object "VK SocialAccount" as VK
object "Himera SourceRecord" as SR
Individual --> VK : POSSIBLE_SOCIAL_ACCOUNT
Username --> VK : HAS_SOCIAL_ACCOUNT
SR --> VK : MENTIONS (Himera, unchanged)
@enduml
```

`SocialAccount` properties set from VK (fields VK did not return are left as
they were, so values from Himera or other enrichers are not erased):

| Property                    | Meaning                                         |
|-----------------------------|-------------------------------------------------|
| `vk_id`                     | canonical numeric VK id                         |
| `profile_url`               | `https://vk.com/id<vk_id>` (survives renames)   |
| `username`, `screen_name`   | current short name                              |
| `display_name`              | first + last name                               |
| `profile_picture_url`       | public avatar (`photo_200`)                     |
| `location`                  | public city                                     |
| `birth_date`                | public birth date as VK gives it (`D.M[.YYYY]`) |
| `bio`                       | public status                                   |
| `is_private`                | closed page                                     |
| `vk_deactivated`            | raw API flag `deleted` / `banned` (see below)   |
| `source`, `fetched_at`      | `vk`, UTC time of the request                   |
| `match_status`, `match_evidence`, `matched_individual` | `individual_to_vk` only |

### `deactivated` is not proof that a page is blocked

With a service key VK answers as an anonymous app. A live page whose owner hid
it from such viewers comes back as `deactivated: banned` with the placeholder
name "Заблокированный пользователь", while a logged-in user sees it in full
(observed on a real profile on 2026-11-14). City, birth date and avatar may
still be returned. The enrichers therefore store only the raw flag in
`vk_deactivated`, never set `is_suspended`, never write the placeholder name,
and log "hidden from the API: banned". A new node for such a page is labelled
`VK id<vk_id>`.

### No duplicates

Nodes are merged by their label within a sketch. `socialaccount_to_vk` always
updates the node it was run on. `username_to_vk` and `individual_to_vk` first
look for a `SocialAccount` in the sketch with the same `vk_id`, or with a
`profile_url` pointing to the same id or short name (Himera imports have no
`vk_id` yet), and update that node. A new node is labelled
`<First Last> (VK id<vk_id>)`. Running an enricher again updates the same node.

Limitation: if the sketch already holds two nodes for one VK account (e.g. a
Himera node and one created before it was enriched), they are not merged
automatically; use the graph's merge action.

## 5. Candidates from `individual_to_vk`

Each candidate is compared with the selected `Individual`:

| Status      | Rule                                                                   |
|-------------|------------------------------------------------------------------------|
| `possible`  | first and last name match, nothing else to compare                      |
| `probable`  | name matches and birth date/year and/or city match                      |
| `rejected`  | VK name or birth date contradicts the person; not written, only counted in the log |
| `confirmed` | never set by the enricher; the user sets it by editing `match_status` on the node |

A different city is not a contradiction (people move), nor is a VK name in
another alphabet (`Ivan Ivanov` vs `ИВАНОВ ИВАН`): such a name is not compared
and the evidence says so. For a three-word name the patronymic is dropped from
the search query (third or second word, never the first, so a surname like
`Шостакович` is kept). A matching name, birth
date and city still give only `probable`. A `match_status` of `confirmed` or
`rejected` already on the node (a user decision) is kept on re-runs.
`username_to_vk` sets no status at all: the same nickname is a lead, not proof
of ownership.

`match_status` lives on the account node, so with two persons searched the
last run's status is shown; `matched_individual` names that person.

## 6. External requests

Only `POST https://api.vk.com/method/<method>` with the parameters
`access_token`, `v`, and the method arguments (`user_ids`, `fields`,
`screen_name`, `q`, `count`). Nothing else leaves the server.

## 7. Tests

- `flowsint-enrichers/tests/enrichers/test_vk_client.py`,
  `test_vk_enrichers.py`: fake VK API (`httpx.MockTransport`) and a mocked graph,
  invented profiles only. No token needed.
- `test_vk_smoke.py`: real API, skipped unless `VK_ACCESS_TOKEN` and
  `VK_SMOKE_PROFILE` (a public test profile) are set; `VK_USER_TOKEN` adds the
  search case.
