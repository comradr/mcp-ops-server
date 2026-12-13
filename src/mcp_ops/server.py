"""Минимальный MCP-сервер (JSON-RPC 2.0 по stdio) без внешних зависимостей.

Запуск: python -m mcp_ops.server [--data-dir data]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .ops import TicketStore, reconcile_invoices, search_kb

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "mcp-ops-server", "version": "0.1.0"}

TOOLS = [
    {
        "name": "reconcile_invoices",
        "description": "Сверяет две CSV-выгрузки накладных (например, 1С и склад) по SKU, количеству и сумме.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_a": {"type": "string", "description": "Имя первого CSV-файла внутри data/"},
                "file_b": {"type": "string", "description": "Имя второго CSV-файла внутри data/"},
            },
            "required": ["file_a", "file_b"],
        },
    },
    {
        "name": "search_kb",
        "description": "Ищет релевантные разделы во внутреннем регламенте (data/sop.md).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Поисковый запрос"},
                "top_k": {"type": "integer", "default": 3, "minimum": 1, "maximum": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "create_ticket_draft",
        "description": "Создаёт ЧЕРНОВИК тикета (status=draft) в журнале без отправки клиенту.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "customer": {"type": "string"},
                "category": {"type": "string", "enum": ["billing", "delivery", "returns", "inventory", "other"]},
                "summary": {"type": "string"},
                "priority": {"type": "string", "enum": ["low", "medium", "high"], "default": "medium"},
            },
            "required": ["customer", "category", "summary"],
        },
    },
    {
        "name": "list_tickets",
        "description": "Возвращает список черновиков тикетов из локального журнала.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "Опциональный фильтр статуса (например, draft)"},
            },
        },
    },
]


class McpOpsServer:
    def __init__(self, data_dir: Path, tickets_file: Path | None = None):
        self.data_dir = data_dir
        self.tickets = TicketStore(tickets_file or (data_dir / "tickets.jsonl"))

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params") or {}

        # Уведомления (без id) не требуют ответа по спецификации JSON-RPC 2.0
        if req_id is None and method == "notifications/initialized":
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": SERVER_INFO,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = self._call_tool(params.get("name", ""), params.get("arguments") or {})
            elif method == "resources/list":
                result = {
                    "resources": [
                        {
                            "uri": "ops://sop",
                            "name": "Внутренний регламент операций (SOP)",
                            "mimeType": "text/markdown",
                        }
                    ]
                }
            elif method == "resources/read":
                uri = params.get("uri")
                if uri != "ops://sop":
                    raise ValueError(f"Неизвестный ресурс: {uri}")
                text = (self.data_dir / "sop.md").read_text(encoding="utf-8")
                result = {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(exc)}}

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "reconcile_invoices":
            payload = reconcile_invoices(self.data_dir, args.get("file_a", ""), args.get("file_b", ""))
        elif name == "search_kb":
            payload = search_kb(self.data_dir, args.get("query", ""), top_k=int(args.get("top_k", 3)))
        elif name == "create_ticket_draft":
            payload = self.tickets.create_draft(
                customer=args.get("customer", ""),
                category=args.get("category", "other"),
                summary=args.get("summary", ""),
                priority=args.get("priority", "medium"),
            )
        elif name == "list_tickets":
            payload = self.tickets.list_tickets(status=args.get("status"))
        else:
            raise ValueError(f"Неизвестный инструмент: {name}")

        return {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
            "isError": False,
        }


def run_stdio(server: McpOpsServer) -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
        else:
            resp = server.handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main() -> None:
    ap = argparse.ArgumentParser(description="MCP Ops Server (stdio)")
    ap.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[2] / "data")
    args = ap.parse_args()
    run_stdio(McpOpsServer(args.data_dir))


if __name__ == "__main__":
    main()
