# mcp-ops-server — MCP-сервер для операционных задач (1С / таблицы / регламенты / тикеты)

Минимальный **Model Context Protocol (MCP)** сервер поверх `stdio` (JSON-RPC 2.0) без тяжёлых внешних зависимостей. Показывает, как безопасно дать ИИ-агенту (Claude Desktop, Cursor, любой MCP-клиент) доступ к операционным данным с разделением прав: **чтение выгрузок и регламентов + создание только черновиков тикетов** без необратимых действий.

## Архитектура

```mermaid
flowchart LR
    A[ИИ-агент / MCP-клиент<br/>Claude Desktop, Cursor] <-->|JSON-RPC 2.0 / stdio| S[mcp-ops-server]
    S --> T1[reconcile_invoices<br/>Read-only сверка CSV]
    S --> T2[search_kb / ops://sop<br/>Read-only регламенты]
    S --> T3[create_ticket_draft<br/>Только status=draft]
    T3 --> H[Проверка человеком]
```

## Инструменты и ресурсы

| Имя | Тип | Что делает |
|---|---|---|
| `reconcile_invoices` | Tool (read-only) | Сверяет две CSV-выгрузки (например, 1С и склад) по SKU, количеству и сумме; находит расхождения, недостающие позиции и дубли |
| `search_kb` | Tool (read-only) | Ищет релевантные разделы в регламенте `data/sop.md` |
| `create_ticket_draft` | Tool (safe write) | Создаёт **черновик** тикета (`status=draft`) в `data/tickets.jsonl` — внешняя отправка остаётся за сотрудником |
| `list_tickets` | Tool (read-only) | Показывает текущие черновики тикетов |
| `ops://sop` | Resource | Полный текст операционного регламента |

## Принципы безопасности

- **Изоляция путей (anti path-traversal):** чтение файлов разрешено строго внутри `data/`; абсолютные пути и `../` отклоняются.
- **Принцип минимальных прав:** агент не может менять проводки в 1С или отправлять сообщения клиенту напрямую — только формировать структурированный черновик на проверку.
- **Валидация аргументов:** категории и приоритеты тикетов проверяются по белому списку.

## Быстрый старт и проверка

```bash
pip install -e ".[dev]"
pytest -q                      # 7 тестов (unit + сквозной stdio JSON-RPC + защита путей)
python scripts/demo_client.py  # живой прогон клиент -> MCP-сервер -> сверка демо-выгрузок
```

### Подключение к Claude Desktop / Cursor (`mcpServers`)

```json
{
  "mcpServers": {
    "mcp-ops-server": {
      "command": "python",
      "args": ["-m", "mcp_ops.server", "--data-dir", "/path/to/mcp-ops-server/data"],
      "env": { "PYTHONPATH": "/path/to/mcp-ops-server/src" }
    }
  }
}
```
