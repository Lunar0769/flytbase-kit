from __future__ import annotations

import base64
import json
import os
import struct
import time
import urllib.error
import urllib.request
import zlib


def _make_png(w: int = 64, h: int = 64) -> str:
    raw = b"".join(b"\x00" + b"\xc8\x50\x20" * w for _ in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return base64.b64encode(png).decode("ascii")


PNG_64 = _make_png(64, 64)

CANDIDATES = [
    "gemini-flash-lite-latest",
    "gemini-flash-latest",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
]


def main() -> None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set GEMINI_API_KEY first.")
    for model in CANDIDATES:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        body = json.dumps(
            {
                "contents": [{"parts": [{"text": 'Return JSON {"caption":"..."}'}, {"inlineData": {"mimeType": "image/png", "data": PNG_64}}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
            }
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                out = json.loads(resp.read().decode("utf-8"))
            txt = out["candidates"][0]["content"]["parts"][0]["text"]
            print(f"{model:26s} -> OK ({time.perf_counter() - t0:.2f}s) {txt[:80]!r}")
        except urllib.error.HTTPError as exc:
            err = exc.read().decode("utf-8", errors="replace")
            print(f"{model:26s} -> HTTP {exc.code} ({time.perf_counter() - t0:.2f}s) {err[:140]}")
        except Exception as exc:
            print(f"{model:26s} -> ERR {exc} ({time.perf_counter() - t0:.2f}s)")


if __name__ == "__main__":
    main()
