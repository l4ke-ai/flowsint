# flowsint-himera

Разбор PDF-отчётов Himera Search и их импорт в граф. Как это работает: [docs/himera-import.md](../docs/himera-import.md).

Пакет зависит от `flowsint-core` и `flowsint-types`. Ядро о нём не знает. Таблица `himera_imports` остаётся в моделях ядра вместе с остальной схемой базы.

```bash
uv run pytest
```
