#!/usr/bin/env python3
"""Вход в «личный кабинет» на сайте для маскировки.

Логин — имя клиента в 3x-ui, пароль — его ID подписки (subId).
При верной паре отвечает редиректом на страницу подписки 3x-ui,
иначе возвращает на главную с ?error=1.

Сервис слушает unix-сокет, запросы к /login приходят от nginx.
Базу панели только читает и при каждом входе берёт свежие данные.
"""
import hmac
import json
import os
import socketserver
import sqlite3
import stat
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote

FAIL_URL = "/?error=1"
MAX_BODY = 2048


def read_db(db_path):
    """Настройки подписки и словарь «имя клиента в нижнем регистре → subId»."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    try:
        settings = dict(con.execute(
            "SELECT key, value FROM settings "
            "WHERE key IN ('subPath', 'subPort', 'subEnable')"
        ).fetchall())
        clients = {}
        for (raw,) in con.execute("SELECT settings FROM inbounds"):
            try:
                data = json.loads(raw or "{}")
            except ValueError:
                continue
            for client in data.get("clients") or []:
                email, sub_id = client.get("email"), client.get("subId")
                if email and sub_id:
                    clients.setdefault(email.casefold(), sub_id)
        return settings, clients
    finally:
        con.close()


def sub_url(settings, sub_id, host):
    path = "/" + (settings.get("subPath") or "/sub/").strip("/") + "/"
    port = str(settings.get("subPort") or "2096")
    port_part = "" if port == "443" else f":{port}"
    return f"https://{host}{port_part}{path}{quote(sub_id, safe='')}"


def check_login(settings, clients, login, password, host):
    """Адрес страницы подписки или None, если вход не разрешён."""
    # Бот показывает имя как «@name», поэтому «@» в начале допускаем
    login = login.strip().lstrip("@")
    password = password.strip()
    if not login or not password or settings.get("subEnable") == "false":
        return None
    expected = clients.get(login.casefold())
    # Сравниваем всегда, чтобы время ответа не выдавало существующие логины
    same = hmac.compare_digest((expected or "\0" * 16).encode(), password.encode())
    if expected is None or not same:
        return None
    return sub_url(settings, expected, host)


class Handler(BaseHTTPRequestHandler):
    server_version = "nginx"
    sys_version = ""

    def log_message(self, *args):
        pass

    def _reply(self, code, location=None):
        self.send_response(code)
        if location:
            self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._reply(303, "/")

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self._reply(303, FAIL_URL)
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        try:
            settings, clients = read_db(self.server.db_path)
        except sqlite3.Error:
            return self._reply(503)
        url = check_login(
            settings, clients,
            (form.get("login") or [""])[0],
            (form.get("password") or [""])[0],
            self.server.sub_host,
        )
        self._reply(303, url or FAIL_URL)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def main():
    socket_path = os.environ.get("CABINET_SOCKET", "/run/cabinet-login/http.sock")
    if os.path.exists(socket_path) and stat.S_ISSOCK(os.stat(socket_path).st_mode):
        os.unlink(socket_path)
    server = Server(socket_path, Handler)
    # nginx работает от другого пользователя
    os.chmod(socket_path, 0o666)
    server.db_path = os.environ.get("XUI_DB", "/etc/x-ui/x-ui.db")
    server.sub_host = os.environ["SUB_HOST"]  # домен, на который выписан сертификат
    server.serve_forever()


if __name__ == "__main__":
    main()
