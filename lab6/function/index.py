import base64
import json
import os
import re
from functools import lru_cache

VERSION = "1.1.1"

SAVE_NOTE = """
DECLARE $id AS Utf8;
DECLARE $text AS Utf8;
UPSERT INTO notes (id, text) VALUES ($id, $text);
"""

READ_NOTE = """
DECLARE $id AS Utf8;
SELECT id, text FROM notes WHERE id = $id;
"""


def response(status, data):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps({**data, "version": VERSION}, ensure_ascii=False),
        "isBase64Encoded": False,
    }


@lru_cache(maxsize=1)
def get_pool():
    import ydb
    import ydb.iam

    driver = ydb.Driver(
        endpoint=os.environ["YDB_ENDPOINT"],
        database=os.environ["YDB_DATABASE"],
        credentials=ydb.iam.MetadataUrlCredentials(),
    )
    driver.wait(fail_fast=True, timeout=5)
    return ydb.SessionPool(driver)


def query(sql, parameters):
    import ydb

    def execute(session):
        prepared = session.prepare(sql)
        return session.transaction().execute(
            prepared,
            parameters,
            commit_tx=True,
            settings=ydb.BaseRequestSettings().with_timeout(5).with_operation_timeout(3),
        )

    return get_pool().retry_operation_sync(execute)


def handler(event, context):
    method = event.get("httpMethod") or "GET"
    path = event.get("path") or "/hello"

    if path in ("/", "/hello") and method == "GET":
        parameters = event.get("queryStringParameters") or {}
        name = parameters.get("name") or "Student"
        return response(200, {"message": f"Hello, {name}!"})

    if path == "/notes":
        if method != "POST":
            return response(405, {"error": "Method not allowed"})
        try:
            body = event.get("body") or "{}"
            if event.get("isBase64Encoded"):
                body = base64.b64decode(body, validate=True)
            data = json.loads(body)
        except (ValueError, TypeError):
            return response(400, {"error": "Invalid JSON body"})
        if not isinstance(data, dict):
            return response(400, {"error": "JSON object required"})
        note_id, text = data.get("id"), data.get("text")
        if not isinstance(note_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", note_id):
            return response(400, {"error": "Invalid note id"})
        if not isinstance(text, str) or not text.strip() or len(text) > 4096:
            return response(400, {"error": "Text must contain 1 to 4096 characters"})
        query(SAVE_NOTE, {"$id": note_id, "$text": text})
        return response(200, {"id": note_id, "text": text})

    if path.startswith("/notes/") and method == "GET":
        parameters = event.get("pathParameters") or {}
        note_id = parameters.get("id") or path.rsplit("/", 1)[-1]
        result = query(READ_NOTE, {"$id": note_id})
        if not result[0].rows:
            return response(404, {"error": "Note not found"})
        note = result[0].rows[0]
        return response(200, {"id": note.id, "text": note.text})

    return response(404, {"error": "Not found"})
