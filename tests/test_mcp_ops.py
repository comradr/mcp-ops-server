import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mcp_ops.ops import TicketStore, reconcile_invoices, search_kb
from mcp_ops.server import McpOpsServer

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def test_reconcile_invoices_detects_discrepancies():
    res = reconcile_invoices(DATA, "invoices_1c.csv", "invoices_warehouse.csv")
    assert res["has_discrepancies"] is True
    assert res["matched_count"] == 2
    assert res["only_in_a"] == ["SKU-105"]
    assert res["only_in_b"] == ["SKU-106"]
    skus = [m["sku"] for m in res["mismatches"]]
    assert skus == ["SKU-102", "SKU-103"]


def test_path_traversal_is_blocked():
    with pytest.raises(ValueError):
        reconcile_invoices(DATA, "../README.md", "invoices_warehouse.csv")
    with pytest.raises(ValueError):
        reconcile_invoices(DATA, "/etc/passwd", "invoices_warehouse.csv")


def test_search_kb_returns_relevant_section():
    hits = search_kb(DATA, "права доступа ИИ агента")
    assert hits and hits[0]["section"] == "Права доступа ИИ-агента"


def test_ticket_store_creates_and_lists_drafts(tmp_path):
    store = TicketStore(tmp_path / "tickets.jsonl")
    t = store.create_draft("Склад №1", "inventory", "Расхождение по SKU-102", "high")
    assert t["id"] == "DRAFT-0001" and t["status"] == "draft"
    assert len(store.list_tickets(status="draft")) == 1


def test_ticket_store_rejects_invalid_category(tmp_path):
    store = TicketStore(tmp_path / "tickets.jsonl")
    with pytest.raises(ValueError):
        store.create_draft("Клиент", "invalid_cat", "Описание")


def test_server_protocol_and_resources(tmp_path):
    srv = McpOpsServer(DATA, tickets_file=tmp_path / "tickets.jsonl")
    assert srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    init = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init["result"]["serverInfo"]["name"] == "mcp-ops-server"

    tools = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in tools["result"]["tools"]}
    assert names == {"reconcile_invoices", "search_kb", "create_ticket_draft", "list_tickets"}

    res = srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "ops://sop"}})
    assert "Сверка накладных" in res["result"]["contents"][0]["text"]

    unknown = srv.handle_request({"jsonrpc": "2.0", "id": 4, "method": "no/such"})
    assert unknown["error"]["code"] == -32601


def test_stdio_end_to_end_subprocess(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_ops.server", "--data-dir", str(DATA)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    try:
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {
            "name": "reconcile_invoices",
            "arguments": {"file_a": "invoices_1c.csv", "file_b": "invoices_warehouse.csv"},
        }}) + "\n")
        proc.stdin.flush()
        resp = json.loads(proc.stdout.readline())
        payload = json.loads(resp["result"]["content"][0]["text"])
        assert payload["matched_count"] == 2
        assert payload["only_in_a"] == ["SKU-105"]
    finally:
        proc.terminate()
        proc.wait(timeout=5)
