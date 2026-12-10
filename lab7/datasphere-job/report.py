"""Подготовить отчёт по двум голосовым ответам для редактора галереи."""

import csv
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit


def read_log(path):
    rows = {1: [], 2: []}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"Строка {number} журнала содержит ошибку JSON") from exc
        if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] not in rows:
            raise ValueError(f"В строке {number} ожидается запись с id 1 или 2")
        rows[row["id"]].append(row)
    return rows


def ogg_opus_header(data):
    # В первой странице Ogg за таблицей сегментов начинается пакет OpusHead.
    if len(data) < 28 or data[:6] != b"OggS\x00\x02":
        return False
    header_end = 27 + data[26]
    return data[26] > 0 and data[27] >= 19 and data[header_end:].startswith(b"OpusHead")


def check_row(question_id, row, audio):
    issues = []
    if row.get("key") != f"in/q{question_id}.ogg" or row.get("saved_key") != f"out/a{question_id}.ogg":
        issues.append("Ключ записи не соответствует номеру вопроса")
    if not ogg_opus_header(audio):
        issues.append("Отсутствует заголовок Ogg Opus")
    if row.get("bytes") != len(audio):
        issues.append("Размер файла отличается от указанного в журнале")
    if row.get("sha256") != hashlib.sha256(audio).hexdigest():
        issues.append("Контрольная сумма SHA-256 не совпадает")
    if not isinstance(row.get("text"), str):
        issues.append("Нет исходной расшифровки")
    elif row["text"].strip():
        if (row.get("tool") != "documentation_generative_search" or
                row.get("status") != "completed" or not row.get("call_id") or not row.get("query")):
            issues.append("В журнале нет подтверждения поиска")
        if urlsplit(row.get("source") or "").hostname not in ("yandex.cloud", "aistudio.yandex.ru"):
            issues.append("Нет ссылки на документацию")
    elif row.get("status") != "skipped" or row.get("reason") != "empty_transcript":
        issues.append("Не указана причина пропуска поиска")
    return issues


def make_report(log, first, second, output):
    rows = read_log(log)
    with output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["id", "аудиофайл", "источник", "проверка", "замечание"])
        for question_id, path in enumerate([first, second], 1):
            entries = rows[question_id]
            source = ""
            if len(entries) == 1:
                row = entries[0]
                source = row.get("source") or ""
                issues = check_row(question_id, row, path.read_bytes())
            elif entries:
                issues = ["В журнале несколько записей для одного вопроса"]
            else:
                issues = ["Запись об ответе отсутствует в журнале"]
            status = "Исправить" if issues else "Пройдено"
            writer.writerow([question_id, f"out/a{question_id}.ogg", source, status, ". ".join(issues)])


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit("Использование: python3 report.py log.jsonl a1.ogg a2.ogg report.csv")
    make_report(*(Path(arg) for arg in sys.argv[1:]))
