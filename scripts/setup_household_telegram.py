"""Install the optional Telegram worker on the ControlAnts systemd host."""
import getpass
import json
import os
import pwd
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler

WEB = "controlants-gunicorn.service"
WORKER = "controlants-telegram.service"
SYSTEM = Path("/etc/systemd/system")
SECRET = Path("/etc/controlants-telegram/bot.env")
DROPIN = SYSTEM / (WEB + ".d") / "50-household-telegram.conf"
UNIT = SYSTEM / WORKER
MARKER = "# Managed by ControlAnts household Telegram setup\n"


def systemctl(*args, output=False, check=True):
    return subprocess.run(["systemctl", *args], check=check, text=True,
                          stdout=subprocess.PIPE if output else subprocess.DEVNULL)


def prop(unit, key):
    return systemctl("show", unit, "-p", key, "--value", output=True).stdout.strip()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def verify_bot(token, name):
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ValueError("El formato del token no es válido.")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    def result(method):
        try:
            with opener.open(f"https://api.telegram.org/bot{token}/{method}", timeout=15) as response:
                data = json.load(response)
            if data.get("ok"):
                return data["result"]
        except (URLError, OSError, ValueError):
            pass
        raise ValueError(f"Telegram no ha validado {method}. Comprueba el token y la conexión.")
    identity = result("getMe")
    if not identity.get("is_bot") or identity.get("username", "").casefold() != name.casefold():
        raise ValueError("El token pertenece a otro bot.")
    if result("getWebhookInfo").get("url"):
        raise ValueError("El bot tiene un webhook activo. Se conserva la integración existente.")


def write_file(path, content, mode):
    path.parent.mkdir(mode=0o700 if path == SECRET else 0o755, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(content)
            tmp.flush()
            os.fchmod(tmp.fileno(), mode)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def install(name):
    if os.geteuid() or not sys.stdin.isatty():
        raise ValueError("Ejecuta el instalador con sudo desde una terminal interactiva del VPS.")
    if not re.fullmatch(r"[A-Za-z0-9_]{2,29}[Bb][Oo][Tt]", name):
        raise ValueError("Indica el usuario del bot sin @.")
    if prop(WEB, "ActiveState") != "active":
        raise ValueError("El servicio web de ControlAnts debe estar activo.")
    user = prop(WEB, "User")
    if not re.fullmatch(r"[a-z_][a-z0-9_-]*", user) or pwd.getpwnam(user).pw_uid == 0:
        raise ValueError("No se pudo identificar el usuario sin privilegios de Gunicorn.")
    directory = Path(prop(WEB, "WorkingDirectory"))
    if not re.fullmatch(r"/[A-Za-z0-9/_.-]+", str(directory)) or not (directory / "manage.py").is_file():
        raise ValueError("No se pudo verificar el directorio de trabajo de Django.")
    match = re.search(r"path=(/[A-Za-z0-9/_.-]+/bin/)(?:gunicorn|python[.0-9]*)\b", prop(WEB, "ExecStart"))
    python = Path(match[1]) / "python" if match else directory / "venv/bin/python"
    if not python.is_file():
        raise ValueError("No se ha encontrado el Python del backend.")
    # Check Django's actual connection as its service user before changing the web service.
    probe = "from household.models import Task; Task.objects.exists(); print('Base de Hogar disponible')"
    subprocess.run(["runuser", "-u", user, "--", str(python), "manage.py", "shell", "-c", probe],
                   cwd=directory, check=True, stderr=subprocess.DEVNULL)
    if prop(WORKER, "LoadState") != "not-found" and not UNIT.exists():
        raise ValueError("Ya hay un servicio Telegram gestionado fuera de este instalador.")
    was_active = prop(WORKER, "ActiveState") == "active"
    if not was_active and subprocess.run(["pgrep", "-f", r"manage\.py +household_telegram( |$)"],
                                          stdout=subprocess.DEVNULL).returncode == 0:
        raise ValueError("Ya hay un trabajador de Telegram activo. Revisa su configuración.")
    previous = {}
    for path in (SECRET, DROPIN, UNIT):
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError(f"Revisa el enlace existente en {path}.")
        previous[path] = path.read_bytes() if path.exists() else None
        if previous[path] is not None and not previous[path].startswith(MARKER.encode()):
            raise ValueError(f"Se conserva la configuración existente en {path}.")
    was_enabled = systemctl("is-enabled", "--quiet", WORKER, check=False).returncode == 0
    token = getpass.getpass(f"Token de BotFather para @{name} (entrada oculta): ").strip()
    verify_bot(token, name)
    unit = f"""[Unit]
Description=ControlAnts household Telegram worker
After=network-online.target {WEB}
PartOf={WEB}

[Service]
Type=simple
User={user}
WorkingDirectory={directory}
EnvironmentFile={SECRET}
ExecStart={python} manage.py household_telegram
Restart=on-failure
RestartSec=10
UMask=0077
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
"""
    try:
        write_file(SECRET, (MARKER + f"TELEGRAM_BOT_USERNAME={name}\nTELEGRAM_BOT_TOKEN={token}\n").encode(), 0o600)
        write_file(DROPIN, (MARKER + f"[Service]\nEnvironmentFile={SECRET}\n").encode(), 0o644)
        write_file(UNIT, (MARKER + unit).encode(), 0o644)
        systemctl("daemon-reload")
        systemctl("restart", WEB)
        systemctl("enable", WORKER)
        systemctl("restart", WORKER)
        time.sleep(3)
        if any(prop(service, "ActiveState") != "active" for service in (WEB, WORKER)):
            raise ValueError("El backend o el trabajador no se mantuvo activo.")
    except (Exception, KeyboardInterrupt):
        systemctl("stop", WORKER, check=False)
        if not was_enabled:
            systemctl("disable", WORKER, check=False)
        for path, content in previous.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                write_file(path, content, 0o600 if path == SECRET else 0o644)
        systemctl("daemon-reload")
        systemctl("restart", WEB)
        if was_active:
            systemctl("start", WORKER)
        raise
    print(f"@{name}: Telegram validado. Backend y trabajador activos.")
    print("En ControlAnts abre Hogar → Nilo y Telegram → Preparar enlace personal.")


if __name__ == "__main__":
    try:
        install(sys.argv[1] if len(sys.argv) == 2 else "")
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Instalación detenida: {exc}")
