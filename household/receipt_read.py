"""Del archivo del ticket (PDF o foto) a sus datos, gastando los menos tokens posibles.

Orden de lectura, de más barato a más caro:
1. PDF con texto: se extrae en el servidor y lo leen las reglas de `receipt_parse`.
2. Foto o PDF escaneado: OCR local (tesseract) y las mismas reglas.
3. Solo si las líneas no suman el total impreso se llama a la IA: como texto si
   venía de un PDF con texto, con la imagen (reducida y en grises) si era una foto.

El archivo nunca se guarda ni se registra: solo salen de aquí los datos leídos.
"""
import base64
import io
import json
import subprocess
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.exceptions import ValidationError

from .receipt_parse import from_ai, parse

LIMIT = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
PROMPT = (
    "Lees tickets de compra españoles. Responde solo JSON compacto: "
    '{"s":tienda,"d":"AAAA-MM-DD","t":total_pagado,"a":descuentos_globales,"l":[[nombre,unidades,importe]]}. '
    "Una entrada por producto, con el nombre tal cual aparece. unidades es un entero (1 si se vende al peso). "
    "importe es lo cobrado por esa línea ya con sus descuentos. «a» son solo los cupones o vales aplicados "
    "al ticket entero, en negativo. La suma de importes más «a» debe ser igual a «t». "
    "No incluyas líneas de IVA, pago, puntos ni totales."
)


def ai_enabled():
    return bool(settings.OPENAI_API_KEY and settings.RECEIPT_AI_MODEL)


def pdf_parts(data):
    """Texto del PDF y, si es un escaneo, las imágenes que contiene."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        pages = reader.pages[:6]
        text = "\n".join(page.extract_text() or "" for page in pages)
        images = []
        if len(text.strip()) < 40:
            for page in pages[:3]:
                images += [image.data for image in page.images][:2]
        return text, images
    except Exception:  # pypdf lanza muchos tipos distintos con PDFs dañados
        raise ValidationError("No pude abrir el PDF. Envía una foto del ticket.") from None


def prepare(data):
    """Imagen en grises, con contraste y tamaño adecuado para leer letra pequeña."""
    try:
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        image = Image.open(io.BytesIO(data))
        image = ImageOps.exif_transpose(image).convert("L")
    except Exception:
        raise ValidationError("No pude abrir la imagen. Envía una foto o un PDF del ticket.") from None
    if image.width < 1100:
        factor = min(4, 1300 / image.width)
        image = image.resize((round(image.width * factor), round(image.height * factor)), Image.LANCZOS)
    return ImageOps.autocontrast(image)


def ocr(image, mode):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "spa", "--psm", mode, "-c", "preserve_interword_spaces=1"],
            input=buffer.getvalue(), capture_output=True, timeout=40, check=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.decode("utf-8", errors="replace")


def slices(image):
    """Trozos consecutivos para la IA: un ticket largo en una sola imagen queda ilegible."""
    from PIL import Image
    width = min(image.width, 768)
    if width != image.width:
        image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
    step = round(width * 1.6)
    parts = []
    for top in range(0, image.height, step):
        if len(parts) == 6:
            break
        buffer = io.BytesIO()
        image.crop((0, max(0, top - 24), width, min(image.height, top + step))).save(buffer, "JPEG", quality=70)
        parts.append(base64.b64encode(buffer.getvalue()).decode())
    return parts


def ask_ai(content, opener=None):
    body = json.dumps({
        "model": settings.RECEIPT_AI_MODEL,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": content}],
    }).encode()
    request = Request(settings.OPENAI_BASE_URL.rstrip("/") + "/chat/completions", data=body, headers={
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}", "Content-Type": "application/json"})
    try:
        with (opener or urlopen)(request, timeout=60) as response:
            answer = json.load(response)["choices"][0]["message"]["content"]
        return from_ai(json.loads(answer))
    except (OSError, URLError, HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        # Nunca se incluye el mensaje de la excepción: puede repetir datos de la petición.
        return None


def read(data, allow_ai=True, opener=None):
    """Devuelve (datos, origen). origen: «rules» (PDF), «ocr» (foto sin IA) o «ai»."""
    if not data or len(data) > LIMIT:
        raise ValidationError("El archivo está vacío o es demasiado grande (máximo 8 MB).")
    images, text, source = [data], "", "ocr"
    if data[:5] == b"%PDF-":
        text, images = pdf_parts(data)
        source = "rules"
    best = parse(text) if text.strip() else None
    if best and best["ok"]:
        return best, "rules"
    prepared = []
    if not text.strip():
        source = "ocr"
        prepared = [prepare(image) for image in images[:3]]
        for mode in ("4", "6"):
            found = parse("\n".join(ocr(image, mode) for image in prepared))
            if found["ok"]:
                return found, "ocr"
            if not best or len(found["lines"]) > len(best["lines"]):
                best = found
    if allow_ai and ai_enabled():
        if text.strip():
            content = text[:12000]
        else:
            content = [{"type": "text", "text": "Tramos consecutivos del mismo ticket; pueden solaparse, "
                                                "no repitas líneas."}]
            for image in prepared:
                content += [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + part,
                                                                 "detail": "high"}} for part in slices(image)]
        answer = ask_ai(content, opener)
        if answer and answer["lines"]:
            return answer, "ai"
    if not best or not best["lines"]:
        raise ValidationError("No he podido leer productos en ese ticket. Prueba con una foto más nítida o el PDF.")
    return best, source
