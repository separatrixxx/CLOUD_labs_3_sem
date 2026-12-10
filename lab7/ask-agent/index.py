import json
import os
import re
from urllib.request import Request, urlopen

API = "https://ai.api.cloud.yandex.net/v1/responses"
TOOL = "documentation_generative_search"
DOC_URL = re.compile(
    r"https://(?:yandex\.cloud|aistudio\.yandex\.ru)"
    r"/(?:ru|en)/docs/[\w./%#~-]+"
)
PROMPT = """Ты отвечаешь редактору фотогалереи по документации.
Вызови documentation_generative_search для Yandex Object Storage.
Ищи инструкцию для веб-интерфейса консоли управления.
Редактор слушает ответ. Дай две-три короткие фразы.
Назови нужные кнопки. Команды, код, URI и разметку не озвучивай.
Для сохранённой версии укажи, где её найти и восстановить.
Для временного доступа найди действие «Получить ссылку».
В поисковом запросе сохрани условия вопроса: один снимок,
закрытый бакет и срок доступа на один час, если он задан.
Объясни, как задать срок из вопроса. В ответе скажи явно:
«По подписанной ссылке можно скачать только этот снимок.
Сам бакет останется закрытым». Проверь это по найденной статье.
Последней строкой напиши «Источник: » и точный URL из поиска.
Если подходящей статьи нет, ответь «Источник не найден»."""


class RetryResponse(ValueError):
    pass


def parse_response(reply):
    if reply.get("status") != "completed" or reply.get("error"):
        raise ValueError("AI Studio не завершила запрос")

    items = reply["output"]
    calls = [
        item for item in items
        if item["type"] == "mcp_call" and item["name"] == TOOL
        and item.get("status") in (None, "completed")
        and not item.get("error") and item.get("output")
    ]
    if not calls:
        raise RetryResponse("Нет подтверждённого вызова поиска")

    message = "\n".join(
        part["text"] for item in items if item["type"] == "message"
        for part in item["content"] if part.get("text")
    )
    parts = re.split(r"(?im)^\s*[*# ]*источник\s*:\s*[* ]*", message)
    answer = parts[0].strip()
    cited = DOC_URL.search(parts[-1]) if len(parts) == 2 else None
    source = cited.group().rstrip(".") if cited else ""
    links_by_call = []
    for call in reversed(calls):
        raw = call["output"]
        data = raw if isinstance(raw, str) else json.dumps(raw)
        links = sorted({url.rstrip(".") for url in DOC_URL.findall(data)})
        links_by_call.append((call, links))
        if source in links and answer:
            break
    else:
        call, links = links_by_call[0]
        answer = "В документации не нашлось подтверждения."
        source = ""

    if source and re.search(r"://|aws s3|\x60", answer, re.I):
        raise RetryResponse("Для озвучивания нужен обычный текст")

    args = call["arguments"]
    if isinstance(args, str):
        args = json.loads(args)
    return {
        "answer": answer,
        "source": source,
        "query": args["query"],
        "tool": TOOL,
        "status": "completed" if source else "no_source",
        "call_id": call["id"],
        "response_id": reply["id"],
        "call_status": call.get("status"),
        "response_status": reply["status"],
        "tool_result_links": links,
    }


def handler(event, context):
    question = event["text"].strip()
    if not question:
        raise ValueError("Пустая расшифровка")
    question = re.sub(r"\b(?:пакет|букет)(е|а)?\b", r"бакет\1", question, flags=re.I)
    question = question.replace("версиянирование", "версионирование")
    task = "Вызови documentation_generative_search по вопросу об Object Storage. "
    if "доступ" in question.lower():
        task += (
            "Ищи в Yandex Object Storage инструкцию по кнопке «Получить ссылку» "
            "для скачивания одного снимка из закрытого бакета. "
            "Включи в запрос срок доступа, названный редактором. "
        )
    payload = {
        "model": "gpt://" + os.environ["FOLDER_ID"] + "/aliceai-llm",
        "instructions": PROMPT,
        "input": [{"role": "user", "content": task + question}],
        "tools": [{
            "type": "mcp",
            "server_label": "yc_docs",
            "server_url": os.environ["MCP_URL"],
            "require_approval": "never",
        }],
    }
    token = context.token["access_token"]
    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
    }
    for mode in ("auto", "required"):
        payload["tool_choice"] = mode
        request = Request(API, data=json.dumps(payload).encode(), headers=headers)
        with urlopen(request, timeout=50) as response:
            reply = json.load(response)
        try:
            result = parse_response(reply)
        except RetryResponse:
            if mode == "required":
                raise
            payload["input"][0]["content"] += (
                " Вызови поиск. Опиши кнопки в браузере обычным текстом."
            )
            continue

        answer = result["answer"].lower()
        if result["source"] and "на час" in question.lower():
            terms = (r"подписан", r"час|60 минут|3600 секунд",
                     r"скача|чтени", r"закрыт", r"сним|фото|объект")
            if not all(re.search(term, answer) for term in terms):
                if mode == "required":
                    raise ValueError("В рекомендации пропущено условие")
                payload["input"][0]["content"] = task + question + (
                    " Проверь по статье право чтения одного снимка, "
                    "срок ссылки и то, что бакет останется закрытым. "
                    "Все эти условия должны прозвучать в ответе."
                )
                continue
        if result["source"] or mode == "required":
            return result
