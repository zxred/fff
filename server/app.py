"""Loopback HTTP boundary for Gift Lab. There is intentionally no remote transport."""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .store import ApiError, Store, fail

FILES = {"/":("index.html","text/html; charset=utf-8"),"/index.html":("index.html","text/html; charset=utf-8"),
         "/app.js":("app.js","application/javascript; charset=utf-8"),"/app.css":("app.css","text/css; charset=utf-8"),
         "/icon.svg":("icon.svg","image/svg+xml"),"/favicon.ico":("icon.svg","image/svg+xml")}
SECURITY = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
MAX_BODY = 1024*1024

class LabHTTP(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    # POSIX listener can restart immediately; Windows must keep exclusive ownership.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

    def get_request(self):
        sock, client=super().get_request()
        sock.settimeout(8)
        return sock,client

    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request,address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request,address)
        finally:
            self.slots.release()

class Handler(BaseHTTPRequestHandler):
    server_version = "GiftLab/0.1"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    def log_message(self,*a):
        pass # No phone aliases, gift choices or tokens in log files.

    def end_headers(self):
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy",SECURITY)
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Permissions-Policy","camera=(), microphone=(), geolocation=()")
        super().end_headers()

    def reply(self,status,data,mime="application/json; charset=utf-8"):
        if not isinstance(data,bytes):
            data=json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(data)

    def json_body(self):
        if self.headers.get("Transfer-Encoding") is not None or len(self.headers.get_all("Content-Length",[]))!=1:
            fail(400,"bad_length","Запрос должен иметь один размер тела.")
        if self.headers.get_content_type()!="application/json":
            fail(415,"json_required","Ожидался JSON.")
        try:
            n=int(self.headers.get("Content-Length",""))
        except (ValueError,TypeError):
            fail(400,"bad_length","Длина запроса неверна.")
        if not 0<n<=MAX_BODY:
            fail(413,"too_large","Неверный размер тела запроса.")
        def unique(pairs):
            obj={}
            for k,v in pairs:
                if k in obj: raise ValueError()
                obj[k]=v
            return obj
        def constant(_): raise ValueError()
        try:
            raw=self.rfile.read(n)
            if len(raw)!=n: raise ValueError()
            value=json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=constant)
            if not isinstance(value,dict): raise ValueError()
            # Reject lone surrogate characters before storing/returning them.
            json.dumps(value,ensure_ascii=False).encode("utf-8")
            return value
        except (ValueError,UnicodeError,RecursionError):
            fail(400,"invalid_json","Некорректный JSON.")
    def dispatch(self):
        try:
            s=self.server
            host=f"127.0.0.1:{s.server_port}"
            if len(self.headers.get_all("Host",[]))!=1 or self.headers["Host"]!=host:
                fail(403,"invalid_host","Разрешён только локальный адрес приложения.")
            origins=self.headers.get_all("Origin",[])
            if origins and origins!=["http://"+host]:
                fail(403,"wrong_origin","Разрешена только страница этой песочницы.")
            if self.headers.get("Sec-Fetch-Site","")=="cross-site":
                fail(403,"wrong_origin","Внешний источник запрещён.")
            parsed=urlsplit(self.path)
            if parsed.scheme or parsed.netloc:
                fail(400,"invalid_path","Неверный адрес.")
            path=parsed.path
            if self.command in ("HEAD","GET") and path in FILES:
                name,mime=FILES[path]
                target=s.client_dir/name
                if target.is_symlink() or not target.is_file():
                    fail(404,"no_client","Клиент не установлен; API работает.")
                self.reply(200,target.read_bytes(),mime)
                return
            if not path.startswith("/api/"):
                fail(404,"not_found","Страница не найдена.")
            if self.command not in ("GET","POST"):
                fail(405,"method_not_allowed","Метод не поддерживается.")
            auth=self.headers.get("Authorization","")
            token=auth[7:] if auth.startswith("Bearer ") and len(auth)<=200 else None
            b=self.json_body() if self.command=="POST" else {}
            out=s.store.execute(self.command,path[5:],b,token)
            self.reply(200,out)
        except ApiError as e:self.reply(e.status,{"error":str(e),"code":e.code})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        except sqlite3.OperationalError:self.reply(503,{"error":"Хранилище недоступно. Проверьте права на tdata-lab и свободное место.","code":"store_busy"})
        except (ValueError,OverflowError,UnicodeError):self.reply(400,{"error":"Неверный запрос.","code":"bad_request"})
        except Exception:self.reply(500,{"error":"Внутренняя ошибка Gift Lab.","code":"internal_error"})
    do_HEAD=do_GET=do_POST=do_OPTIONS=do_PUT=do_DELETE=do_PATCH=dispatch


def create_server(data_dir: Path, client_dir: Path, port: int=0):
    """Build and bind a server; caller owns serve_forever/shutdown/server_close."""
    store=Store(data_dir)
    srv=LabHTTP(("127.0.0.1",port),Handler)
    srv.store=store
    srv.client_dir=Path(client_dir).resolve()
    srv.slots=threading.BoundedSemaphore(32)
    return srv
