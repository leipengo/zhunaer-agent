"""Single-process HTTP interface. Platform mode requires an isolated proxy network."""
from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

_WEB = Path(__file__).resolve().parent / "static"
_LOCAL = "127.0.0.1:8765"
_BODY_LIMIT = 8192
_LIFETIME = 1800
_SYNC_WAIT = 2.0
_RETENTION = 120
_FANG = re.compile(r"https://m\.fang\.com/(?:esf|zf)/[a-z]+/[0-9]+_[0-9]+\.html")
_HTTPS = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::[0-9]{1,5})?")
_NETWORKS = tuple(ipaddress.ip_network(cidr) for cidr in
                  ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7"))


@dataclass
class _Task:
    job: str = field(default_factory=lambda: secrets.token_hex(16))
    ready: threading.Event = field(default_factory=threading.Event)
    result: tuple[dict, int] | None = field(default=None, repr=False)
    detached: bool = False


@dataclass
class _Session:
    expires: float
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    used: set[str] = field(default_factory=set, repr=False)
    times: deque = field(default_factory=deque)
    polls: deque = field(default_factory=deque)
    task: _Task | None = None


def _private_peer() -> bool:
    # Use the actual socket peer, never client-supplied forwarding headers.
    try:
        peer = ipaddress.ip_address(request.remote_addr or "")
        return any(peer in net for net in _NETWORKS)
    except ValueError:
        return False


def _valid_origin(platform: bool) -> bool:
    site = request.headers.get("Sec-Fetch-Site")
    if site not in (None, "same-origin"):
        return False
    origin = request.headers.get("Origin")
    if origin is None:
        return request.method == "GET"
    if not platform:
        return origin == "http://" + _LOCAL
    # A trusted browser's Fetch Metadata header survives proxy Host rewriting.
    # Without it require a full host match. Never infer origin from forwarded headers.
    return bool(_HTTPS.fullmatch(origin)) and (
        site == "same-origin" or origin[8:] == request.headers.get("Host", "").lower().removesuffix(":443")
    )


def _unique(pairs):
    data = dict(pairs)
    if len(pairs) != len(data):
        raise ValueError
    return data


def _input() -> tuple[str, str | None]:
    body = json.loads(request.get_data(cache=False).decode("utf-8"), object_pairs_hook=_unique)
    if request.path == "/api/result":
        if (not isinstance(body, dict) or set(body) != {"job"} or not isinstance(body["job"], str)
                or not re.fullmatch(r"[0-9a-f]{32}", body["job"])):
            raise ValueError
        return body["job"], None
    inspect = request.path == "/api/inspect"
    keys = {"text", "url"} if inspect else {"text"}
    if not isinstance(body, dict) or set(body) != keys:
        raise ValueError
    text, url = body["text"], body.get("url")
    if (not isinstance(text, str) or not text.strip() or len(text) > 600
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", text)):
        raise ValueError
    if inspect and (not isinstance(url, str) or len(url) > 200 or not _FANG.fullmatch(url)):
        raise ValueError
    return text.strip(), url


def _lookup(text, url):
    from .engine import run
    return run(text, url=url)


def _prune(queue, now):
    while queue and queue[0] <= now - 60:
        queue.popleft()


def _error(message, status):
    return jsonify(error=message), status


def create_app(platform: bool = False) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=_BODY_LIMIT, MAX_FORM_PARTS=1, MAX_FORM_MEMORY_SIZE=_BODY_LIMIT)
    app.json.ensure_ascii = False
    app.logger.disabled = True
    cookie = "__Secure-zhunaer" if platform else "zhunaer_local"
    sessions: dict[str, _Session] = {}
    recent = deque()
    lock = threading.Lock()
    slots = threading.BoundedSemaphore(3)

    @app.before_request
    def guard():
        if platform:
            if not _private_peer():
                return _error("请通过平台访问。", 403)
        elif request.headers.get("Host") != _LOCAL or request.remote_addr != "127.0.0.1":
            return _error("仅支持本机访问。", 403)
        if request.path.startswith("/api/"):
            if not _valid_origin(platform):
                return _error("请从原页面发起请求。", 403)
            if request.query_string:
                return _error("接口不接受查询参数。", 400)
            if request.method == "GET" and request.path == "/api/session":
                return
            if request.method != "POST":
                return _error("不支持此请求方式。", 405)
            if request.mimetype != "application/json":
                return _error("请提交 JSON 格式的请求。", 415)
            if request.content_length is None or request.content_length > _BODY_LIMIT:
                return _error("请求长度不符合要求。", 413)

    @app.after_request
    def protect(response):
        frames = "'self' https://openagent.org https://*.openagent.org" if platform else "'none'"
        response.headers.update({
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Security-Policy": (
                "default-src 'none'; connect-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'none'; "
                f"frame-ancestors {frames}"
            ),
        })
        if not platform:
            response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.errorhandler(Exception)
    def failure(exc):
        if isinstance(exc, HTTPException):
            return _error("页面不存在或请求格式不正确。", exc.code or 400)
        return _error("本次查询未完成，请稍后再试。", 500)

    @app.get("/healthz")
    def health():
        return Response("ok", mimetype="text/plain")

    @app.get("/")
    @app.get("/<name>")
    def page(name="index.html"):
        if name not in ("index.html", "app.js", "style.css"):
            return _error("找不到页面。", 404)
        return send_from_directory(_WEB, name, conditional=False, etag=False)

    @app.get("/api/session")
    def start():
        now = time.monotonic()
        with lock:
            for old in [k for k, v in sessions.items() if v.expires <= now and v.task is None]:
                del sessions[old]
            sid = request.cookies.get(cookie)
            session = sessions.get(sid)
            if session is None:
                if len(sessions) >= 160:
                    return _error("当前使用人数较多，请稍后再试。", 429)
                sid = secrets.token_urlsafe(32)
                session = sessions[sid] = _Session(now + _LIFETIME)
            csrf = session.csrf
        response = jsonify(csrf=csrf, platform=platform)
        # Omitting Path scopes the cookie to this app's proxied /api directory.
        response.set_cookie(cookie, sid, secure=platform, httponly=True,
                            samesite="None" if platform else "Strict", partitioned=platform, path=None)
        return response

    def discard(session, job_id):
        with lock:
            if session.task is not None and session.task.job == job_id:
                session.task = None

    def work(session, task, text, url):
        try:
            result = (_lookup(text, url), 200)
        except ValueError:
            result = ({"error": "请检查找房需求、字数和房源链接。"}, 400)
        except Exception:
            result = ({"error": "本次查询未完成，请稍后再试。"}, 500)
        with lock:
            slots.release()
            task.result = result
            task.ready.set()
            if task.detached:
                # Retain only an unclaimed reply. The timer never references its data.
                timer = threading.Timer(_RETENTION, discard, (session, task.job))
                timer.daemon = True
                timer.start()

    def collect(session, task):
        with lock:
            if session.task is not task:
                return _error("结果已领取或过期。", 404)
            if not task.ready.is_set():
                task.detached = True
                return jsonify(pending=True, job=task.job), 202
            session.task = None
            body, status = task.result
        return jsonify(body), status

    @app.post("/api/search")
    @app.post("/api/inspect")
    @app.post("/api/result")
    def find():
        now = time.monotonic()
        polling = request.path == "/api/result"
        sid = request.cookies.get(cookie)
        nonce = request.headers.get("X-Request-ID", "")
        csrf = request.headers.get("X-CSRF-Token", "")
        try:
            text, url = _input()
        except (ValueError, RecursionError):
            return _error("请检查找房需求、字数和房源链接。", 400)
        with lock:
            session = sessions.get(sid)
            if not session or (session.expires <= now and not (polling and session.task)):
                return _error("匿名会话已过期，请重新提交。", 401)
            if not csrf.isascii() or not secrets.compare_digest(csrf, session.csrf):
                return _error("页面校验失败，请刷新页面。", 403)
            if not re.fullmatch(r"[0-9a-f]{32}", nonce):
                return _error("缺少有效的请求编号。", 400)
            if nonce in session.used:
                return _error("此请求已受理，请勿重复提交。", 409)
            if polling:
                task = session.task
                if task is None or not task.detached or not secrets.compare_digest(task.job, text):
                    return _error("未找到本页的任务或结果已经过期。", 404)
                _prune(session.polls, now)
                if len(session.polls) >= 80:
                    return _error("查询进度过于频繁。", 429)
                session.polls.append(now)
            else:
                if session.task is not None:
                    return _error("已有请求正在处理，请稍后再提交。", 409)
                _prune(session.times, now)
                _prune(recent, now)
                if len(session.times) >= 12 or len(recent) >= 48 or not slots.acquire(blocking=False):
                    return _error("查询较多，请稍后再试。", 429)
                recent.append(now)
                session.times.append(now)
                session.task = task = _Task()
            session.used.add(nonce)
        if not polling:
            try:
                threading.Thread(target=work, args=(session, task, text, url), daemon=True).start()
            except RuntimeError:
                with lock:
                    slots.release()
                    session.task = None
                return _error("服务繁忙，请稍后再试。", 503)
            task.ready.wait(_SYNC_WAIT)
        return collect(session, task)

    return app


def main():
    from waitress import serve
    parser = argparse.ArgumentParser(description="住哪儿 · 租房与买房助手")
    parser.add_argument("--platform", action="store_true", help="仅用于隔离的平台沙箱，禁止直接面向公网")
    platform = parser.parse_args().platform
    for logger in ("waitress", "waitress.queue", "waitress.channel", "werkzeug"):
        logging.getLogger(logger).disabled = True
    serve(create_app(platform), host="0.0.0.0" if platform else "127.0.0.1",
          port=8091 if platform else 8765, threads=8, ident="app",
          max_request_body_size=_BODY_LIMIT + 1, max_request_header_size=32768,
          channel_timeout=150, connection_limit=64, expose_tracebacks=False,
          clear_untrusted_proxy_headers=True)


if __name__ == "__main__":
    main()
