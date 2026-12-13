"""Операционные инструменты для MCP-сервера: сверка накладных, база регламентов, черновики тикетов."""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_WORD = re.compile(r"[a-zа-яё0-9]+", re.IGNORECASE)
VALID_PRIORITIES = {"low", "medium", "high"}
VALID_CATEGORIES = {"billing", "delivery", "returns", "inventory", "other"}


def _safe_path(base_dir: Path, relative_name: str) -> Path:
    """Разрешает чтение только внутри base_dir (защита от path traversal)."""
    if not relative_name or Path(relative_name).is_absolute():
        raise ValueError("Укажите относительное имя файла внутри data/")
    base = base_dir.resolve()
    target = (base / relative_name).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError("Доступ за пределы рабочей директории запрещён") from exc
    if not target.is_file():
        raise FileNotFoundError(f"Файл не найден: {relative_name}")
    return target


def _load_invoice_csv(path: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    rows: dict[str, dict[str, Any]] = {}
    duplicates: list[str] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sku = (row.get("sku") or "").strip()
            if not sku:
                continue
            if sku in rows:
                duplicates.append(sku)
            rows[sku] = {
                "sku": sku,
                "name": (row.get("name") or "").strip(),
                "qty": int(row.get("qty") or 0),
                "amount": round(float(row.get("amount") or 0.0), 2),
            }
    return rows, duplicates


def reconcile_invoices(base_dir: Path, file_a: str, file_b: str) -> dict[str, Any]:
    """Сверяет две выгрузки (например, 1С и склад) по артикулу (sku), количеству и сумме."""
    path_a = _safe_path(base_dir, file_a)
    path_b = _safe_path(base_dir, file_b)
    a, dup_a = _load_invoice_csv(path_a)
    b, dup_b = _load_invoice_csv(path_b)

    only_in_a = sorted(set(a) - set(b))
    only_in_b = sorted(set(b) - set(a))
    mismatches = []
    matched = 0

    for sku in sorted(set(a) & set(b)):
        ra, rb = a[sku], b[sku]
        if ra["qty"] != rb["qty"] or ra["amount"] != rb["amount"]:
            mismatches.append({
                "sku": sku,
                "name": ra["name"] or rb["name"],
                "qty_a": ra["qty"],
                "qty_b": rb["qty"],
                "amount_a": ra["amount"],
                "amount_b": rb["amount"],
                "amount_diff": round(rb["amount"] - ra["amount"], 2),
            })
        else:
            matched += 1

    return {
        "file_a": file_a,
        "file_b": file_b,
        "matched_count": matched,
        "only_in_a": only_in_a,
        "only_in_b": only_in_b,
        "duplicates_a": dup_a,
        "duplicates_b": dup_b,
        "mismatches": mismatches,
        "has_discrepancies": bool(only_in_a or only_in_b or dup_a or dup_b or mismatches),
    }


def search_kb(base_dir: Path, query: str, kb_file: str = "sop.md", top_k: int = 3) -> list[dict[str, Any]]:
    """Ищет релевантные разделы в Markdown-регламенте."""
    path = _safe_path(base_dir, kb_file)
    text = path.read_text(encoding="utf-8")
    sections: list[tuple[str, str]] = []
    title, lines = None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if title is not None:
                sections.append((title, "\n".join(lines).strip()))
            title, lines = line[3:].strip(), []
        elif title is not None:
            lines.append(line)
    if title is not None:
        sections.append((title, "\n".join(lines).strip()))

    q_tokens = {w[:5] for w in _WORD.findall(query.lower().replace("ё", "е")) if len(w) >= 3}
    if not q_tokens:
        return []

    scored: list[dict[str, Any]] = []
    for sec_title, body in sections:
        doc_tokens = Counter(w[:5] for w in _WORD.findall(f"{sec_title} {sec_title} {body}".lower().replace("ё", "е")))
        overlap = sum(1 for t in q_tokens if doc_tokens[t] > 0)
        if overlap:
            scored.append({
                "section": sec_title,
                "score": round(overlap / len(q_tokens), 2),
                "excerpt": body[:400],
            })
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[: max(1, min(top_k, 10))]


@dataclass
class TicketStore:
    path: Path

    def create_draft(self, customer: str, category: str, summary: str, priority: str = "medium") -> dict[str, Any]:
        customer = (customer or "").strip()[:120]
        summary = (summary or "").strip()[:600]
        category = (category or "other").strip().lower()
        priority = (priority or "medium").strip().lower()
        if not customer or not summary:
            raise ValueError("Поля customer и summary обязательны")
        if category not in VALID_CATEGORIES:
            raise ValueError(f"Недопустимая категория '{category}'. Доступны: {sorted(VALID_CATEGORIES)}")
        if priority not in VALID_PRIORITIES:
            raise ValueError(f"Недопустимый приоритет '{priority}'. Доступны: {sorted(VALID_PRIORITIES)}")

        existing = self.list_tickets()
        ticket = {
            "id": f"DRAFT-{len(existing) + 1:04d}",
            "status": "draft",  # агент создаёт только черновик, отправку подтверждает человек
            "customer": customer,
            "category": category,
            "priority": priority,
            "summary": summary,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ticket, ensure_ascii=False) + "\n")
        return ticket

    def list_tickets(self, status: str | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        items = [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if status:
            items = [x for x in items if x.get("status") == status]
        return items
