"""Private-chat menus. Free-text replies use the same commands as the web app."""
import os
import re

from .commands import HELP, family_members, interpret
from .models import Task
from .telegram_checkout import dispatch


def keyboard(*rows):
    return {"keyboard": list(rows), "resize_keyboard": True, "is_persistent": True}


HOME = keyboard(["Compra y despensa", "Tareas y avisos"], ["Gastos", "Películas y series"], ["Guardados"])
SECTIONS = {
    "Compra y despensa": keyboard(["Empezar compra", "Retomar borrador"], ["Añadir producto", "Registrar compra"],
                                 ["Enviar ticket"], ["Lista", "Inventario"], ["Menú"]),
    "Tareas y avisos": keyboard(["Nueva tarea", "Crear aviso"], ["Mis tareas", "Tareas"],
                               ["Asignar tarea", "Completar tarea"], ["Menú"]),
    "Películas y series": keyboard(["Añadir película", "Añadir serie"], ["Ocio", "Menú"]),
}
# The prompt text comes back in Telegram's reply_to_message. No unfinished
# operation is shared between users or lost when the worker restarts.
PROMPTS = {
    "Nueva tarea": ("¿Qué tarea quieres añadir?", "Tarea"),
    "Crear aviso": ("¿Cuándo y qué debo recordarte? Por ejemplo: mañana a las 9 sacar la basura, "
                    "o cada martes tirar el vidrio.", "Aviso"),
    "Asignar tarea": ("Indica el número de tarea y el usuario. Ejemplo: 12 a blanca.", "Asignar"),
    "Completar tarea": ("¿Qué número de tarea has terminado?", "Hecha"),
    "Añadir producto": ("¿Qué necesitas? Puedes poner varios, con o sin cantidad: leche, 2 pan y huevos. "
                        "También puedes mandarlo como nota de voz.", "Apunta"),
    "Registrar compra": ("¿Qué has comprado? Puedes poner varios, con o sin cantidad: leche, 2 pan y huevos.", "Compré"),
    "Añadir película": ("¿Qué película quieres guardar?", "Ver película"),
    "Añadir serie": ("¿Qué serie quieres guardar?", "Ver serie"),
}
PREFIXES = {prompt: prefix for prompt, prefix in PROMPTS.values()}
# Earlier prompt texts, so replies to messages sent before an update still work.
PREFIXES["¿Qué cantidad y producto necesitas? Por ejemplo, 2 leche."] = "Apunta"
PREFIXES["¿Qué cantidad y producto has comprado? Por ejemplo, 2 leche."] = "Compré"
PREFIXES["¿Cuándo y qué debo recordarte? Escribe DD/MM/AAAA HH:MM y el recordatorio."] = "Aviso"
MAX_TEXT = 500


def assignment_tasks(account, before=None):
    pending = Task.objects.filter(family=account.family).exclude(state=Task.State.DONE).order_by("-pk")
    if before:
        pending = pending.filter(pk__lt=before)
    tasks = list(pending[:9])
    if not tasks:
        return "No hay tareas pendientes en esta lista.", SECTIONS["Tareas y avisos"]
    rows = [[f"Elegir tarea #{t.pk} · {t.title[:50]}"] for t in tasks[:8]]
    if len(tasks) > 8:
        rows.append([f"Más tareas desde #{tasks[7].pk}"])
    return "¿Qué tarea quieres asignar?", keyboard(*rows, ["Menú"])


def assignment_members(account, task_id):
    task = Task.objects.filter(pk=task_id, family=account.family).exclude(state=Task.State.DONE).first()
    if not task:
        return "Esa tarea ya no está pendiente. Vuelve a elegirla.", SECTIONS["Tareas y avisos"]
    rows = [[f"Asignar #{task.pk} a mí"]]
    for member in family_members(account.family).exclude(pk=account.user_id):
        label = member.get_full_name() or member.username
        rows.append([f"{label[:55]} · tarea #{task.pk} · usuario #{member.pk}"])
    return f"¿Quién se encarga de «{task.title}»?", keyboard(*rows, ["Menú"])


def menu_reply(account, message, bot=None):
    if message.get("voice"):
        return voice_reply(account, message, bot)
    text = message.get("text", "").strip()
    if text.casefold() in {"/menu", "/menú", "menú", "menu", "/start", "/cancelar"}:
        return "¿Qué quieres hacer?", HOME
    ticket = receipt_reply(account, message, text, bot)
    if ticket is not None:
        return ticket
    from .saved import telegram_saved
    saved = telegram_saved(account, message)
    if saved is not None:
        return saved
    if text in SECTIONS:
        return text + " · Elige una opción.", SECTIONS[text]
    if text == "Enviar ticket":
        return ("Envíame la foto o el PDF del ticket. Leo los productos, los paso al inventario, "
                "los quito de la lista y preparo el gasto. Antes de guardar te enseño el resumen."), HOME
    if text == "Gastos":
        return "¿Qué quieres hacer con tus gastos?", keyboard(["Añadir gasto", "Ver gastos"], ["Retomar borrador", "Menú"])
    if text == "Ver gastos":
        origin = os.environ.get("CONTROLANTS_WEB_URL", "https://juancarloscruz.tech").rstrip("/")
        return "Abre ControlAnts para registrar o consultar tus gastos.", {"inline_keyboard": [
            [{"text": "Añadir gasto", "url": origin + "/expenses/new"},
             {"text": "Ver gastos", "url": origin + "/expenses"}],
        ]}
    if text == "Asignar tarea":
        return assignment_tasks(account)
    more = re.fullmatch(r"Más tareas desde #(\d{1,18})", text)
    if more:
        return assignment_tasks(account, more[1])
    selected = re.fullmatch(r"Elegir tarea #(\d{1,18}) · [\s\S]*", text)
    if selected:
        return assignment_members(account, selected[1])
    chosen = re.fullmatch(r"[\s\S]* · tarea #(\d{1,18}) · usuario #(\d{1,18})", text)
    if chosen:
        return interpret(account.user, account.family, f"Asignar #{chosen[1]} a id:{chosen[2]}"), SECTIONS["Tareas y avisos"]
    if text in PROMPTS:
        return PROMPTS[text][0], {"force_reply": True}
    parent = message.get("reply_to_message") or {}
    prefix = PREFIXES.get(parent.get("text")) if parent.get("from", {}).get("is_bot") else None
    if prefix and not text.startswith("/"):
        if not text or len(prefix) + 1 + len(text) > MAX_TEXT:
            return parent["text"], {"force_reply": True}
        text = f"{prefix} {text}"
    if not prefix:
        checkout_reply = dispatch(account, message, bot=bot)
        if checkout_reply:
            return checkout_reply
    reply = interpret(account.user, account.family, text[:MAX_TEXT])
    if prefix and reply == HELP:
        return parent["text"], {"force_reply": True}
    if text.casefold().startswith(("compré ", "compre ", "he comprado ")):
        confirmation = re.search(r"Para aceptar: (Confirmar compra [0-9]+)$", reply)
        if confirmation:
            return reply, keyboard([confirmation[1]], ["Menú"])
    return reply, HOME


def receipt_reply(account, message, text, bot):
    """Foto o PDF de un ticket: inventario, lista y gasto de una vez (ver receipts.py)."""
    from .models import TelegramBasket
    from .receipts import ORDER, telegram_reply
    if message.get("photo") or message.get("document"):
        basket = TelegramBasket.objects.filter(account=account).first()
        if message.get("photo") and basket and basket.contents.get("stage") == "cost":
            return None  # «Añadir gasto» está esperando la foto solo para leer el total
        return telegram_reply(account, message, bot)
    if ORDER.fullmatch(" ".join(text.split())):
        return telegram_reply(account, message, bot)
    return None


def voice_reply(account, message, bot):
    """Transcribe a voice note and handle it exactly like the same text typed."""
    from .voice import transcribe
    heard = transcribe(bot, message["voice"])
    parent = message.get("reply_to_message") or {}
    replying = parent.get("from", {}).get("is_bot") and parent.get("text") in PREFIXES
    reply, markup = menu_reply(account, {**{k: v for k, v in message.items() if k != "voice"}, "text": heard}, bot)
    if reply == HELP and not replying:
        reply = "No sé qué hacer con eso. Prueba, por ejemplo: «Apunta leche, pan y huevos»."
    if isinstance(markup, dict) and markup.get("force_reply"):
        # The bot reads the prompt back from reply_to_message: keep it unchanged.
        return reply, markup
    return f"🎙️ «{heard}»\n{reply}", markup
