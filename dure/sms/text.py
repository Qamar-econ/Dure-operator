"""SMS text helpers: keep messages in the GSM-7 alphabet and split long ones."""
from __future__ import annotations

GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
REPLACE = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", "·": "-", "→": "->", "°": " ", "×": "x", "±": "+/-",
           "≈": "about ", "≤": "up to ", "≥": "at least ", "€": "EUR ", "\u00a0": " ", "\u2009": " ", "\u202f": " "}
LIMIT = 160


def to_gsm(text: str) -> str:
    out = []
    for ch in text:
        ch = REPLACE.get(ch, ch)
        out.append(ch if all(c in GSM7 for c in ch) else "?")
    return "".join(out)


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Split into SMS parts, keeping whole lines together where possible; prefix 'i/n'."""
    text = to_gsm(text).strip()
    if len(text) <= limit:
        return [text]
    body = limit - 6  # room for "10/10 "
    pieces: list[str] = []
    for line in text.split("\n"):
        if len(line) <= body:
            pieces.append(line)
            continue
        cur = ""
        for w in line.split(" "):
            while len(w) > body:
                if cur:
                    pieces.append(cur); cur = ""
                pieces.append(w[:body]); w = w[body:]
            if cur and len(cur) + 1 + len(w) > body:
                pieces.append(cur); cur = w
            else:
                cur = f"{cur} {w}" if cur else w
        if cur:
            pieces.append(cur)
    parts, cur = [], ""
    for pc in pieces:
        if cur and len(cur) + 1 + len(pc) > body:
            parts.append(cur); cur = pc
        else:
            cur = f"{cur}\n{pc}" if cur else pc
    if cur:
        parts.append(cur)
    n = len(parts)
    return [f"{i+1}/{n} {p}" for i, p in enumerate(parts)]
