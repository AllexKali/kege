"""Контрольная сумма попытки (КЕГЭ)."""
import hashlib
from typing import Dict, List

from app.models.models import StudentAnswer, Task


def attempt_checksum(tasks: Dict, answers: List[StudentAnswer]) -> str:
    answer_map = {row.task_id: row for row in answers}
    parts = []
    for task_id, task in sorted(tasks.items(), key=lambda item: (item[1].number or 0, str(item[0]))):
        row = answer_map.get(task_id)
        user_answer = (row.user_answer if row is not None else "") or ""
        payload = row.payload if row is not None else None
        text = user_answer
        if payload:
            text = f"{text} {payload}"
        parts.append(f"{task.number}:{text.strip()}")
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    number = int(digest[:16], 16) % 10000000000
    raw = f"{number:010d}"
    return "-".join(raw[i:i + 2] for i in range(0, 10, 2))