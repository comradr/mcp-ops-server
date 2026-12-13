"""Сквозное демо: запускает MCP-сервер как подпроцесс и общается с ним по stdio (JSON-RPC 2.0)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def rpc(proc: subprocess.Popen, payload: dict) -> dict:
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    return json.loads(line)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_ops.server", "--data-dir", str(ROOT / "data")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )
    try:
        init = rpc(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        print("1) initialize ->", init["result"]["serverInfo"])

        tools = rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        print("2) tools/list ->", [t["name"] for t in tools["result"]["tools"]])

        rec = rpc(proc, {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "reconcile_invoices",
                "arguments": {"file_a": "invoices_1c.csv", "file_b": "invoices_warehouse.csv"},
            },
        })
        print("3) reconcile_invoices ->\n" + rec["result"]["content"][0]["text"])

        kb = rpc(proc, {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "search_kb", "arguments": {"query": "расхождение накладных 1С"}},
        })
        print("4) search_kb ->\n" + kb["result"]["content"][0]["text"])
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
