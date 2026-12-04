"""Private-chat menus. Free-text replies use the same commands as the web app."""
import os
import re

from .commands import HELP, interpret


def keyboard(*rows):
    return {"keyboard": list(rows), "resize_keyboard": True, "is_persistent": True}


HOME = keyboard(["Compra y despensa", "Tareas y avisos"], ["Gastos", "Películas y series"])
SECTIONS = {
    "Compra y despensa": keyboard(["Añadir producto", "Registrar compra"], ["Lista", "Inventario"], ["Menú"]),
    "Tareas y avisos": keyboard(["Nueva tarea", "Crear aviso"], ["Mis tareas", "Tareas"],
                               ["Asignar tarea", "Completar tarea"], ["Menú"]),
    "Películas y series": keyboard(["Añadir película", "Añadir serie"], ["Ocio", "Menú"]),
}
# The prompt text comes back in Telegram's reply_to_message. No unfinished
# operation is shared between users or lost when the worker restarts.
PROMPTS = {
    "Nueva tarea": ("¿Qué tarea quieres añadir?", "Tarea"),
    "Crear aviso": ("¿Cuándo y qué debo recordarte? Escribe DD/MM/AAAA HH:MM y el recordatorio.", "Aviso"),
    "Asignar tarea": ("Indica el número de tarea y el usuario. Ejemplo: 12 a blanca.", "Asignar"),
    "Completar tarea": ("¿Qué número de tarea has terminado?", "Hecha"),
    "Añadir producto": ("¿Qué cantidad y producto necesitas? Por ejemplo, 2 leche.", "Apunta"),
    "Registrar compra": ("¿Qué cantidad y producto has comprado? Por ejemplo, 2 leche.", "Compré"),
    "Añadir película": ("¿Qué película quieres guardar?", "Ver película"),
    "Añadir serie": ("¿Qué serie quieres guardar?", "Ver serie"),
}
PREFIXES = {prompt: prefix for prompt, prefix in PROMPTS.values()}


def menu_reply(account, message):
    text = message.get("text", "").strip()
    if text.casefold() in {"/menu", "/menú", "menú", "menu", "/start", "/cancelar"}:
        return "¿Qué quieres hacer?", HOME
    if text in SECTIONS:
        return text + " · Elige una opción.", SECTIONS[text]
    if text == "Gastos":
        origin = os.environ.get("CONTROLANTS_WEB_URL", "https://juancarloscruz.tech").rstrip("/")
        return "Abre ControlAnts para registrar o consultar tus gastos.", {"inline_keyboard": [
            [{"text": "Añadir gasto", "url": origin + "/expenses/new"},
             {"text": "Ver gastos", "url": origin + "/expenses"}],
        ]}
    if text in PROMPTS:
        return PROMPTS[text][0], {"force_reply": True}
    parent = message.get("reply_to_message") or {}
    prefix = PREFIXES.get(parent.get("text")) if parent.get("from", {}).get("is_bot") else None
    if prefix and not text.startswith("/"):
        if not text or len(prefix) + 1 + len(text) > 250:
            return parent["text"], {"force_reply": True}
        text = f"{prefix} {text}"
    reply = interpret(account.user, account.family, text[:250])
    if prefix and reply == HELP:
        return parent["text"], {"force_reply": True}
    if text.casefold().startswith(("compré ", "compre ")):
        confirmation = re.search(r"Para aceptar: (Confirmar compra [0-9]+)$", reply)
        if confirmation:
            return reply, keyboard([confirmation[1]], ["Menú"])
    return reply, HOME
