"""Optional private, on-device OCR for labels *printed* on real estate photos.

Only the recognized words are boxed. A label does not prove ownership, a
working garage door, a connection between rooms, or the actual floor area.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading

# Only emit room names and nearby short measurements. Never return arbitrary
# text such as a phone number, address, instructions or brand watermark.
_GROUPS = (
    (("车库", "车房", "库门", "可关门", "内门入户"), ("车库", "车房", "車庫", "車房")),
    (("停车位", "车位"), ("车位", "停车位", "停車位")),
    (("阳台",), ("阳台", "陽台", "生活阳台", "景观阳台")),
    (("露台",), ("露台",)),
    (("独卫", "卫生间", "卫浴", "洗手间"), ("卫生间", "衛生間", "洗手间", "主卫", "次卫", "独卫", "卫浴")),
    (("电梯",), ("电梯", "電梯", "电梯厅")),
    (("花园", "院子"), ("花园", "花園", "私家花园", "庭院", "前院", "后院", "入户花园")),
    (("地下室",), ("地下室",)),
    (("厨房",), ("厨房", "廚房", "中厨", "西厨")),
    (("卧室", "居室"), ("卧室", "主卧", "次卧", "居室", "睡房", "主卧室", "次卧室")),
    (("客厅", "餐厅"), ("客厅", "餐厅", "客餐厅", "客廳", "餐廳", "客餐廳")),
    (("书房",), ("书房", "書房")),
)
_MEASURE = re.compile(r"(\d{1,3}(?:\.\d{1,2})?)(㎡|m²|m2|平米|平方米|m)?", re.I)
_WORKER = threading.BoundedSemaphore(1)
_MAX_BYTES = 12 * 1024 * 1024
_BASE_ENV = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"}


def _run(command, folder, timeout, data=b""):
    # No inherited tokens, project cwd, shell or user-controlled arguments.
    env = dict(_BASE_ENV, HOME=str(folder), TMPDIR=str(folder))
    with subprocess.Popen(
        command, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
    ) as child:
        try:
            output, _ = child.communicate(input=data, timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            raise
        if child.returncode != 0:
            raise subprocess.CalledProcessError(child.returncode, command)
        return output


def _private(path: Path, *, directory: bool) -> bool:
    info = path.lstat()
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    return correct_type and info.st_uid == os.getuid() and (info.st_mode & 0o077) == 0


def _build():
    """Use only system toolchains and a private Darwin per-user cache."""
    import fcntl

    toolchains = (
        ("/Library/Developer/CommandLineTools/usr/bin/swiftc",
         "/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk"),
        ("/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/swiftc",
         "/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk"),
    )
    pair = next(((c, s) for c, s in toolchains if Path(c).is_file() and Path(s).is_dir()), None)
    if pair is None:
        return None
    compiler, sdk = pair
    cache_dir = _run(["/usr/bin/getconf", "DARWIN_USER_CACHE_DIR"], "/", 2).decode().strip()
    if not cache_dir or not Path(cache_dir).is_absolute() or not _private(Path(cache_dir), directory=True):
        return None
    cache = Path(cache_dir) / "zhunaer-vision"
    cache.mkdir(mode=0o700, exist_ok=True)
    if not _private(cache, directory=True):
        return None
    source = Path(__file__).with_name("recognize.swift").read_bytes()
    version = hashlib.sha256(source + os.uname().release.encode() + os.uname().machine.encode()).hexdigest()[:20]
    binary = cache / ("ocr-" + version)
    if binary.exists():
        return binary if _private(binary, directory=False) else None
    # Concurrent services should not launch multiple compilers on first use.
    fd = os.open(cache / "build.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if binary.exists():
            return binary if _private(binary, directory=False) else None
        with tempfile.TemporaryDirectory(dir=cache) as build:
            folder = Path(build)
            (folder / "recognize.swift").write_bytes(source)
            _run([compiler, "-sdk", sdk, "-module-cache-path", "modules",
                  "-j", "2", "recognize.swift", "-o", "scan"], folder, 60)
            executable = folder / "scan"
            if not executable.is_file():
                return None
            executable.chmod(0o700)
            executable.replace(binary)
    return binary


def _read(data):
    binary = _build()
    if binary is None:
        return []
    with tempfile.TemporaryDirectory(dir=binary.parent) as temp:
        raw = _run([str(binary)], temp, 7, data)
    return json.loads(raw) if raw and len(raw) <= 200_000 else []


def _labels(rows, words):
    """Match strict labels, optionally including an immediately adjacent size."""
    names, measures, marks = [], [], []
    if not isinstance(rows, list):
        return []
    for row in rows[:200]:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            continue
        text = "".join(row["text"].split())
        rect = tuple(row.get(k) for k in ("x", "y", "w", "h"))
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in rect):
            continue
        x, y, width, height = rect
        if not (0 <= x < 1 and 0 <= y < 1 and 0 < width <= 1 and 0 < height <= 1):
            continue
        box = x, y, min(1, x + width), min(1, y + height)
        word = text.rstrip("0123456789")
        if word in words and len(text) - len(word) <= 2:
            names.append((text, box))
        else:
            size = _MEASURE.fullmatch(text)
            if size and (size[2] or "." in size[1]):
                # Vision can drop a superscript ². Never invent a unit.
                unit = size[2] or ""
                measures.append((size[1] + ("" if unit.lower() == "m" else unit), box))
    for name, (x, y, right, bottom) in names:
        height = bottom - y
        nearby = [
            (number, (a, b, c, d)) for number, (a, b, c, d) in measures
            if -0.2 * height <= b - bottom <= 0.45 * height
            and abs((a + c) - (x + right)) <= 0.6 * (right - x)
            and 0.4 * height <= d - b <= 1.4 * height
        ]
        if len(nearby) == 1:
            number, (a, b, c, d) = nearby[0]
            name += " " + number
            x, right, bottom = min(x, a), max(right, c), max(d, bottom)
        marks.append(dict(label=name, source="图中文字", x=x, y=y, w=right-x, h=bottom-y))
    return marks[:24]


def locate(jpeg: bytes, features: list[str]) -> list[dict]:
    """Return normalized boxes with a top-left origin. Fail closed if unavailable."""
    if sys.platform != "darwin" or not isinstance(jpeg, bytes) or not (12 <= len(jpeg) <= _MAX_BYTES):
        return []
    if not (jpeg.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")) or
            (jpeg[:4] == b"RIFF" and jpeg[8:12] == b"WEBP")):
        return []
    words = {name for terms, names in _GROUPS
             if any(t in f for f in features if isinstance(f, str) for t in terms)
             for name in names}
    if not words or not _WORKER.acquire(timeout=1):
        return []
    try:
        return _labels(_read(jpeg), words)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    finally:
        _WORKER.release()
