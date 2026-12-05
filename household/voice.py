"""Transcribe a Telegram voice note so the bot can treat it as typed text.

The audio is downloaded from Telegram and sent to the speech-to-text endpoint
configured in OPENAI_BASE_URL with OPENAI_API_KEY. Only the transcript is kept:
the audio is never stored or logged.
"""
import json
import re
import uuid
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.exceptions import ValidationError

LIMIT = 2 * 1024 * 1024
MAX_SECONDS = 90
HINT = "Lista de la compra y tareas del hogar en español. Ejemplo: Apunta leche, 2 pan y huevos."


def enabled():
    return bool(settings.OPENAI_API_KEY and settings.TELEGRAM_VOICE_MODEL)


def multipart(fields, filename, data):
    boundary = uuid.uuid4().hex
    body = b""
    for name, value in fields.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                 f"{value}\r\n").encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
             "Content-Type: audio/ogg\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def download(bot, voice):
    if voice.get("file_size", 0) > LIMIT or voice.get("duration", 0) > MAX_SECONDS:
        raise ValidationError(f"La nota de voz es demasiado larga. Envía una de menos de {MAX_SECONDS} segundos.")
    from .telegram import TelegramUnavailable
    try:
        meta = bot.call("getFile", file_id=voice["file_id"])
    except TelegramUnavailable:
        raise ValidationError("Telegram no ha entregado la nota de voz. Vuelve a enviarla.") from None
    path = meta.get("file_path", "")
    if not re.fullmatch(r"voice/[A-Za-z0-9_.-]+", path) or meta.get("file_size", 0) > LIMIT:
        raise ValidationError("Envía el mensaje como nota de voz de Telegram.")
    try:
        url = bot.base.replace("api.telegram.org/bot", "api.telegram.org/file/bot") + path
        with bot.opener.open(Request(url), timeout=10) as response:
            data = response.read(LIMIT + 1)
    except (OSError, URLError, HTTPException):
        raise ValidationError("No pude descargar la nota de voz. Vuelve a enviarla.") from None
    if len(data) > LIMIT:
        raise ValidationError("La nota de voz es demasiado larga.")
    return data


def transcribe(bot, voice, opener=None):
    if not enabled():
        raise ValidationError("Las notas de voz no están activadas en este servidor. Escribe el mensaje.")
    if bot is None:
        raise ValidationError("No pude recibir la nota de voz. Escribe el mensaje.")
    data = download(bot, voice)
    body, content_type = multipart({"model": settings.TELEGRAM_VOICE_MODEL, "language": "es",
                                    "prompt": HINT, "response_format": "json"}, "voz.ogg", data)
    request = Request(settings.OPENAI_BASE_URL.rstrip("/") + "/audio/transcriptions", data=body,
                      headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                               "Content-Type": content_type})
    try:
        with (opener or urlopen)(request, timeout=settings.ASSISTANT_PROVIDER_TIMEOUT_SECONDS) as response:
            text = json.load(response).get("text", "")
    except (OSError, URLError, HTTPException, ValueError, AttributeError):
        # Never include the exception message: it may echo request details.
        raise ValidationError("No pude entender la nota de voz. Inténtalo de nuevo o escríbelo.") from None
    text = " ".join(str(text).split()).rstrip(".")
    if not text:
        raise ValidationError("No he oído nada en la nota de voz. Inténtalo de nuevo.")
    return text[:500]
