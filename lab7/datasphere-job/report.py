import csv
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit


def read_log(path):
    rows = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            rows.setdefault(row["id"], []).append(row)
    if set(rows) - {1, 2}:
        raise ValueError("В журнале есть неизвестный id вопроса")
    return rows


def check_row(number, rows, audio_path):
    saved_key = f"out/a{number}.ogg"
    source = ""
    issues = []
    if len(rows) != 1:
        issues.append("В журнале должна быть одна запись с этим id")
    else:
        row = rows[0]
        source = row.get("source") or ""
        url = urlsplit(source)
        if row.get("key") != f"in/q{number}.ogg" or row.get("saved_key") != saved_key:
            issues.append("Ключи вопроса и ответа не совпадают с id")
        if not all(row.get(field) for field in ("text", "query", "answer", "call_id")):
            issues.append("Не хватает расшифровки, запроса, ответа или ID вызова")
        if (row.get("tool") != "documentation_generative_search"
                or row.get("status") != "completed"
                or row.get("call_status") not in (None, "completed")
                or row.get("response_status") != "completed"):
            issues.append("Нет подтверждения вызова поиска")
        if (url.scheme != "https" or url.netloc not in {"yandex.cloud", "aistudio.yandex.ru"}
                or not url.path.startswith(("/ru/docs/", "/en/docs/"))
                or source not in (row.get("tool_result_links") or [])):
            issues.append("Ссылка не подтверждена результатом поиска")
        if audio_path.is_file():
            audio = audio_path.read_bytes()
            if not audio.startswith(b"OggS") or b"OpusHead" not in audio[:64]:
                issues.append("Файл не в формате Ogg Opus")
            if len(audio) != row.get("bytes"):
                issues.append("Не совпадает размер")
            if hashlib.sha256(audio).hexdigest() != row.get("sha256"):
                issues.append("Не совпадает SHA-256")
        else:
            issues.append("Файл аудиоответа отсутствует")
    return number, saved_key, source, "Исправить" if issues else "Пройдено", ", ".join(issues)


def make_report(log_path, first_audio, second_audio, report_path):
    rows = read_log(log_path)
    with report_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("id", "ключ ответа", "статья", "проверка", "замечание"))
        for number, path in enumerate((first_audio, second_audio), 1):
            writer.writerow(check_row(number, rows.get(number, []), path))


if __name__ == "__main__":
    make_report(*(Path(arg) for arg in sys.argv[1:]))
