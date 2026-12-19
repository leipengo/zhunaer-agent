"""Constrained fetcher for public listings and their photos. No cookies."""
from __future__ import annotations
import ipaddress
import re
import socket
import ssl
import time
import zlib
from urllib.parse import parse_qs, urlsplit
from urllib.request import build_opener, HTTPSHandler, HTTPRedirectHandler, Request

import certifi

_PAGE = re.compile(r"/(?:esf_bs|esf|zf)/[a-z]{1,24}(?:_[0-9]{1,9})?/(?:[mp][0-9]{1,10},[0-9]{1,10}/|[0-9]{1,5}_[0-9]{1,15}\.html)?")
_SSL = ssl.create_default_context()
_SSL.load_verify_locations(certifi.where())


def allowed(url: str) -> bool:
    if not isinstance(url, str) or not url.isascii() or not url.isprintable() or len(url)>1300:
        return False
    if any(c in url for c in ("\\"," ","#", "@","..")):
        return False
    try:
        parts = urlsplit(url)
        if parts.scheme != "https":
            return False
        if parts.netloc == "m.fang.com":
            args = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
            return bool(_PAGE.fullmatch(parts.path) and set(args) <= {"keyword","purpose"}
                        and all(len(v)==1 and re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9·]{1,32}", v[0])
                                for v in args.values()))
        return bool(re.fullmatch(r"[a-z0-9-]+\.soufunimg\.com", parts.netloc)
                    and re.fullmatch(r"/[a-zA-Z0-9_./%-]+\.(?:jpg|jpeg|webp|png)", parts.path, re.I)
                    and re.fullmatch(r"[a-zA-Z0-9_=.%&-]{0,150}", parts.query))
    except ValueError:
        return False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get_bytes(url: str, *, limit: int=2_500_000, timeout: float=8) -> bytes:
    if not allowed(url):
        raise ValueError("来源地址不受支持")
    host = urlsplit(url).hostname
    addrs = socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    if not addrs or any(not ipaddress.ip_address(r[4][0]).is_global for r in addrs):
        raise ValueError("仅支持公开房源地址")
    opener = build_opener(NoRedirect(), HTTPSHandler(context=_SSL))
    req = Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; Zhunaer/1.0; +https://github.com/leipengo/zhunaer-agent)",
                               "Accept-Language":"zh-CN", "Accept-Encoding":"gzip"})
    end=time.monotonic()+timeout
    with opener.open(req,timeout=timeout) as response:
        if response.status != 200 or int(response.headers.get("Content-Length") or "0")>limit:
            raise ValueError("来源未返回可读取的内容")
        body=bytearray()
        while len(body)<=limit:
            if time.monotonic()>end:
                raise TimeoutError("来源响应超时")
            chunk=response.read(min(65536,limit+1-len(body)))
            if not chunk:
                break
            body.extend(chunk)
    if body.startswith(b"\x1f\x8b"):
        dec=zlib.decompressobj(31)
        body=dec.decompress(bytes(body),limit+1)
        if not dec.eof:
            raise ValueError("压缩数据异常")
    if not body or len(body)>limit:
        raise ValueError("来源内容大小异常")
    return bytes(body)
