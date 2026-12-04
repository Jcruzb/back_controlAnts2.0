"""Read a Telegram photo locally. Only a proposed description and total leave this function."""
import re
import subprocess
from urllib.error import URLError
from urllib.request import Request

from rest_framework.exceptions import ValidationError

LIMIT = 5 * 1024 * 1024
AMOUNT = r"[0-9]{1,8}(?:[.,][0-9]{2})"


def receipt_fields(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    merchant = next((line[:80] for line in lines if re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3}", line)), "Compra")
    for line in reversed(lines):
        if re.search(r"\bTOTAL\b", line, re.I) and not re.search(r"\b(IVA|AHORRO|DESCUENTO|BASE)\b", line, re.I):
            amounts = re.findall(r"(?<![\d.,])" + AMOUNT + r"(?![\d.,])", line)
            if amounts:
                return merchant, amounts[-1]
    return merchant, None


def read_photo(bot, photos):
    photo = photos[-1]
    if photo.get("file_size", 0) > LIMIT:
        raise ValidationError("La foto es demasiado grande. Envía una foto más pequeña o escribe comercio e importe.")
    from .telegram import TelegramUnavailable
    try:
        meta = bot.call("getFile", file_id=photo["file_id"])
    except TelegramUnavailable:
        raise ValidationError("Telegram no ha entregado la foto. Reenvíala o escribe comercio e importe.") from None
    path = meta.get("file_path", "")
    if not re.fullmatch(r"photos/[A-Za-z0-9_.-]+", path) or meta.get("file_size", 0) > LIMIT:
        raise ValidationError("Envía el ticket como foto o escribe comercio e importe.")
    try:
        # Keep the secret inside the process; never pass the Telegram URL to an external command.
        url = bot.base.replace("api.telegram.org/bot", "api.telegram.org/file/bot") + path
        with bot.opener.open(Request(url), timeout=8) as response:
            data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValidationError("Foto demasiado grande.")
        result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "spa", "--psm", "6"],
                                input=data, capture_output=True, timeout=10, check=True)
    except (OSError, URLError, subprocess.SubprocessError):
        raise ValidationError("No pude leer la foto. Usa Añadir gasto y escribe comercio e importe.") from None
    return receipt_fields(result.stdout.decode("utf-8", errors="replace"))
