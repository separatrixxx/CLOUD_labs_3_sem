import hashlib
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen

TTS_URL = "https://tts.api.cloud.yandex.net/speech/v1/tts:synthesize"
STORAGE_URL = "https://storage.yandexcloud.net"
OUTPUT_KEYS = {"out/a1.ogg", "out/a2.ogg"}


def handler(event, context):
    text = event["text"].strip()
    key = event["key"]
    if not text or len(text) > 5000 or "://" in text:
        raise ValueError("Для озвучивания нужен обычный текст без ссылок")
    if key not in OUTPUT_KEYS:
        raise ValueError("Неизвестный ключ аудиоответа")

    authorization = "Bearer " + context.token["access_token"]
    form = urlencode({"text": text, "lang": "ru-RU", "voice": "alena", "format": "oggopus"}).encode()
    tts = Request(TTS_URL, data=form, headers={
        "Authorization": authorization,
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urlopen(tts, timeout=20) as response:
        audio = response.read()
    if not audio.startswith(b"OggS") or b"OpusHead" not in audio[:64]:
        raise ValueError("SpeechKit не вернул Ogg Opus")

    bucket = os.environ["BUCKET_NAME"]
    upload = Request(f"{STORAGE_URL}/{bucket}/{key}", data=audio, method="PUT", headers={
        "Authorization": authorization,
        "Content-Type": "audio/ogg",
    })
    with urlopen(upload, timeout=15):
        pass
    return {"saved_key": key, "bytes": len(audio), "sha256": hashlib.sha256(audio).hexdigest()}
