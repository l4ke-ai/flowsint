# Локальная языковая модель (Ollama)

Общий LLM-провайдер поддерживает OpenAI-совместимый API Ollama.
Укажите в `.env` точное имя уже установленной модели (см. `ollama list`):

```dotenv
LLM_PROVIDER=ollama
LLM_MODEL=huihui-12k
OLLAMA_BASE_URL=http://host.docker.internal:11434/v1
```

При запуске Python непосредственно на хосте используйте
`http://127.0.0.1:11434/v1` (значение по умолчанию). При запуске
через Docker сервер Ollama должен принимать подключения из сети контейнеров.
Ограничьте доступ к Ollama доверенной локальной сетью; не публикуйте его API
в интернете.

Локальный клиент не использует системные прокси: `HTTP(S)_PROXY`, `NO_PROXY` и
`SSL_CERT_FILE` для Ollama игнорируются. Поэтому `OLLAMA_BASE_URL` должен
указывать на сервер, доступный напрямую (localhost, Docker-хост, локальная сеть);
удалённый HTTPS-endpoint за корпоративным прокси или CA не поддерживается.

Алиас `host.docker.internal` добавлен только в `docker-compose.dev.yml`. В prod-стеке
задайте `OLLAMA_BASE_URL` с достижимым адресом или добавьте в свой override для
`api` и `celery`:

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```

Если `LLM_MODEL` не задан, чат не включается, а в логе появляется предупреждение.

Для проверки изменений запустите dev-стек из исходников. Ключ OpenRouter и запись
в Vault для Ollama не требуются. Автоматического переключения в облако нет.
Эта настройка относится к общему LLM-слою, а не к отдельному импортёру Himera.

## Проверка на реальной модели

Обычные тесты провайдера проверяют HTTP-запросы с подменой ответа.
Для проверки реально запущенной модели используйте (из корня репозитория):

```bash
AUTH_SECRET=test-only REDIS_URL=redis://127.0.0.1:6379/0 \
  OLLAMA_LIVE_TEST=1 LLM_PROVIDER=ollama \
  LLM_MODEL=huihui-12k \
  OLLAMA_BASE_URL=http://127.0.0.1:11434/v1 \
  uv run --package flowsint-core pytest flowsint-core/tests/core/llm -q
```

Тесты используют только синтетический запрос, проверяют обычное завершение
и потоковую выдачу.

Интеграционные тесты на реальной модели (`ChatService`, генерация шаблонов, русский
язык, длинный контекст) лежат в `flowsint-core/tests/integration`. Первый прогон
занимает несколько минут из-за загрузки модели:

```bash
AUTH_SECRET=test-only REDIS_URL=redis://127.0.0.1:6379/0 \
  OLLAMA_LIVE_TEST=1 LLM_MODEL=huihui-12k \
  uv run --package flowsint-core pytest flowsint-core/tests/integration -q
```

Тесты пропускаются, если сервер недоступен или модели нет в `ollama list`. Без `OLLAMA_LIVE_TEST=1` они не обращаются к модели.
