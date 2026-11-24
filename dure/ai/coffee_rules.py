"""Coffee rules engine v2.1 (Tetum and English), ported line by line from the hackathon build
(Qamar-econ/Dure ai/coffee/rules.js). tools/check_coffee_rules.py runs both engines on every test
set and must find no difference.

parse(text, expect) -> dict with lang, crop, kg, ask (USD/kg), any, grade, yes/no, q (questions),
sure (the rules engine answers on its own) and the routing signals used by route_v2().
"""
from __future__ import annotations

import re
import unicodedata

A = re.ASCII          # JavaScript's \b, \w and \s are ASCII-only; keep the port identical


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(ch for ch in s if not ("̀" <= ch <= "ͯ"))
    s = unicodedata.normalize("NFC", s)
    return re.sub(r"[’'`]", "", s)


def lev(a: str, b: str) -> int:
    m, n = len(a), len(b)
    if abs(m - n) > 2:
        return 9
    d = [[i] + [0] * n for i in range(m + 1)]
    for j in range(1, n + 1):
        d[0][j] = j
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (0 if a[i - 1] == b[j - 1] else 1))
    return d[m][n]


LEX = {
    "coffee": ["coffee", "coffe", "cofee", "kofi", "kafe", "kafeh", "cafe", "kopi", "parchment", "perchment", "pergaminho"],
    "other": ["potato", "potatoes", "batata", "cabbage", "repolho", "tomato", "tomatoes", "tomate", "onion", "cebola", "corn",
              "milho", "maize", "rice", "foos", "vegetables", "modo"],
    "unit": ["kg", "kgs", "kilo", "kilos", "kilu", "kilus", "quilo", "quilos", "kilogram", "kilograms", "kilograma"],
    "cent": ["sentavu", "sentavus", "sentavos", "centavos", "sen", "cent", "cents", "c", "ct"],
    "dollar": ["dollar", "dollars", "dolar", "usd"],
    "sell": ["fan", "faan", "sell", "selling", "sale", "hakarak", "want"],
    "priceW": ["folin", "presu", "harga", "price", "minimu", "minimum", "min", "least", "lowest"],
    "good": ["diak", "good", "nice", "great", "clean", "furak", "kapaas", "moos", "mos"],
    "mid": ["normal", "regular", "ok-ish", "mediu", "average", "notbad", "soso"],
    "bad": ["aat", "bad", "poor", "damaged", "broken", "wet", "mouldy", "moldy", "mould", "fuhuk", "dodok", "bokon", "rotten"],
    "very": ["los", "loos", "very", "really"],
    "greet": ["bondia", "botarde", "bonoite", "hello", "hi", "hey"],
    "any": ["any", "anything", "whatever", "laimporta"],
}
LANGW = {
    "tet": ["bondia", "botarde", "bonoite", "diak", "los", "fan", "faan", "sentavu", "kilu", "kafe", "bele", "hau", "ha", "ita", "ami",
            "nia", "nee", "neebe", "hakarak", "atu", "folin", "presu", "aat", "obrigadu", "laimporta", "loos", "lae", "furak", "iha",
            "ho", "no", "ba", "moos", "mos", "dolar", "deit", "mak", "sei", "simu", "hatene", "uitoan", "barak", "balun", "maran",
            "metan", "bokon", "fuhuk", "minimu", "tinan", "ohin", "aban", "maun", "mana", "kilograma", "sin", "sim", "sentavos",
            "centavos", "hotu-hotu", "uluk", "hein", "saida", "hira", "ruma", "leten",
            "ajuda", "udan", "tempu", "dalan", "kamioneta", "kareta", "osan", "selu", "tama", "ona", "seidauk", "bainhira", "oinsa",
            "tuku", "mai", "ka", "favor", "favór", "obrigada", "botarde", "ida", "iha", "husi", "fulan", "kotuk", "sae", "tun", "uza",
            "lori", "saku", "dure"],
    "en": ["coffee", "grade", "quality", "sell", "selling", "good", "bad", "price", "cents", "hello", "hi", "want", "very", "have", "of",
           "the", "yes", "no", "any", "not", "clean", "parchment", "i", "my", "is", "it", "and", "for", "but", "some", "about",
           "around", "fine", "go", "ahead", "nope", "yep", "thanks", "please", "lowest", "per", "take", "sorry", "can", "dry", "wet",
           "kilos", "minimum", "morning", "quality", "sure", "whatever", "dollar", "dollars", "okay", "ok",
           "help", "weather", "rain", "raining", "road", "truck", "pickup", "pick", "up", "paid", "pay", "paying", "payment", "money",
           "when", "where", "what", "whats", "how", "much", "tell", "me", "did", "do", "does", "today", "todays", "tomorrow", "now",
           "thank", "thanks", "you", "u", "work", "get", "will", "come", "coming", "time", "week", "this", "buyers", "are", "price",
           "prices", "pls", "hi", "hello", "need", "number", "arrived", "receive", "sacks", "sack", "drop", "leave", "who", "or",
           "last", "again", "nah", "wait", "forecast", "send", "evening", "lot"],
}
NOFUZZ = ["would", "could", "should", "there", "where", "these", "those", "which", "while", "about", "pick", "price"]
FUZZ_KEYS = ["coffee", "other", "unit", "cent", "sell", "good", "bad", "any", "priceW"]


def find(tok: str):
    for k, words in LEX.items():
        if tok in words:
            return {"k": k, "fixed": None}
    if len(tok) >= 5 and tok not in NOFUZZ:
        for k in FUZZ_KEYS:
            for w in LEX[k]:
                if len(w) < 4:
                    continue
                if lev(tok, w) <= (2 if len(w) >= 6 else 1):
                    return {"k": k, "fixed": w}
    return None


YES = ["yes", "y", "ya", "yeah", "yep", "sure", "ok", "okay", "loos", "ls", "sin", "sim"]
NO = ["no", "n", "nope", "lae", "nah"]

_NOP = [re.compile(p, A) for p in (
    r" (la|lae|laos|la'os) (bele|diak|di'ak|hakarak|konkorda|simu|fan|aseita|aceita|lae) ", r" labele ", r" ladiak ", r" seidauk ",
    r" keta (fan|faan) ", r" hein (uluk|lai|tan) ",
    r" (no|nope|nah|not now|not yet|not at|not for|not this|not that|dont|don't|do not|wait|later|cancel|stop|never) ",
    r" (tidak|tdk|nggak|gak|belum|jangan) ", r" (nao|não) ", r" lae ", r" la ", r" n ")]
_YESP = [re.compile(r" (loos|los|lo'os|ls|sin|sim|siin|yes|ya|yah|yeah|yep|yup|ok|oke|okay|okey|k|sure|fine|deal|agree|agreed|go|sell|"
                    r"confirm|confirmed|aseita|aceita|aceito|konkorda|konkordu|setuju|iya|boleh|bele|diak|di'ak|simu) ", A)]
_NEGPAIR = re.compile(r" (la|lae|laos|la'os|not|dont|don't|do not) (bele|diak|di'ak|hakarak|konkorda|simu|fan|aseita|aceita|sell|go|"
                      r"agree|ok) ", A)


def yes_no(text: str):
    s = " " + re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", norm(text))).strip() + " "
    no = any(r.search(s) for r in _NOP)
    s2 = _NEGPAIR.sub(" ", s)
    yes = any(r.search(s2) for r in _YESP)
    if no and yes:
        return None
    return "yes" if yes else "no" if no else None


NW = {"sanulu": 10, "ruanulu": 20, "tolunulu": 30, "haatnulu": 40, "limanulu": 50, "neennulu": 60, "hitunulu": 70, "ualunulu": 80,
      "sianulu": 90, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
      "eighty": 80, "ninety": 90, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60, "setenta": 70,
      "oitenta": 80, "noventa": 90, "cem": 100}
ID_UNITS = {"dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9}
TET_UNITS = {"ida": 1, "rua": 2, "tolu": 3, "haat": 4, "lima": 5}


def words2num(t: str) -> str:
    t = re.sub(r"\b(dua|tiga|empat|lima|enam|tujuh|delapan|sembilan)\s+puluh\b", lambda m: str(ID_UNITS[m.group(1)] * 10), t, flags=A)
    t = re.sub(r"\bseratus\b", "100", t, flags=A)
    t = re.sub(r"\b(one|two|three)\s+(dollar|dollars|dolar)\b",
               lambda m: f"{ {'one': 1, 'two': 2, 'three': 3}[m.group(1)]} {m.group(2)}", t, flags=A)
    t = re.sub(r"\batus\s+(ida|rua|tolu|haat|lima)\b", lambda m: str(TET_UNITS[m.group(1)] * 100), t, flags=A)
    t = re.sub(r"\b(a|one)\s+hundred\b", "100", t, flags=A)
    return re.sub(r"\b[a-z]+\b", lambda m: str(NW[m.group(0)]) if m.group(0) in NW else m.group(0), t, flags=A)


def money(t: str) -> str:
    t = re.sub(r"(?<![\d.])(\d{1,2})\s*(?:dolar|dollar|dollars|dolares)\s+(\d{1,2})\b(?:\s*(?:sentavu|sentavus|sentavos|centavos|cents?|sen|c)\b)?",
               lambda m: f" ${m.group(1)}.{m.group(2).rjust(2, '0')} ", t, flags=A)
    return re.sub(r"(?<![\d.])(\d{1,2})\s*(?:dolar|dollar|dollars|dolares)\b(?!\s*\d)", lambda m: f" ${m.group(1)} ", t, flags=A)


FOREIGN = ["saya", "mau", "jual", "berapa", "selamat", "pagi", "siang", "sore", "bagus", "tolong", "kirim", "hari", "ini", "ada",
           "boleh", "saja", "kualitas", "terima", "kasih", "bom", "boa", "vendo", "quero", "vender", "tenho", "para", "preco",
           "obrigado", "ate", "seco", "dolares", "quilos", "minimo", "nina", "kahawa", "nzuri", "habari", "sabini"]
QTOPICS = ["price", "weather", "pickup", "pay", "help"]
QW = {
    "priceWord": re.compile(r"\b(price|prices|presu|folin|harga|rate|cost)\b", A),
    "priceStrong": re.compile(r"\b(how much|how many dollars|hira|what|whats|tell|hatene|know|saida|check)\b", A),
    "payForPrice": re.compile(r"\b(paying|(buyers?|they|others|people) pay|pay for|pay per)\b", A),
    "weather": re.compile(r"\b(weather|forecast|rain|raining|rains|rainy|udan|tempu|klima|road|roads|dalan|storm|flood|floods|landslide)\b", A),
    "pickup": re.compile(r"\bpick (it|them|\w+) up\b|\b(pick ?up|pickups|collect|collection|truck|trucks|kamioneta|kareta|drop|deliver|"
                         r"delivery|bring)\b|\btuku hira\b|\bsakus?\b.*\b(neebe|where|bainhira|when)\b|\b(neebe|where|bainhira|when)\b.*\bsakus?\b", A),
    "pay": re.compile(r"\b(paid|payment|payments|money|osan|selu|transfer|transferred|receive|received|cash)\b|\b(pay me|get pay|you pay me|when pay)\b", A),
    "helpStrong": re.compile(r"\b(help|ajuda|ajudu)\b", A),
    "helpWeak": re.compile(r"\b(how does|how do i|how to|how it works|what can i|who is this|who are you|what is (dure|this)|dure saida|"
                           r"saida mak dure|ida nee saida)\b|\boinsa( \w+){0,3} (fan|uza|sell)\b", A),
}
QFIX = {"hw": "how", "wen": "when", "wat": "what", "wats": "whats", "wht": "what", "payed": "paid", "pyd": "paid", "pric": "price",
        "tmrw": "tomorrow", "tmr": "tomorrow", "wheather": "weather"}
QKEYS = ["weather", "pickup", "price", "money", "payment", "kamioneta", "tomorrow", "raining", "truck", "ajuda", "folin", "bainhira"]
QKEEP = ["prices", "trucks", "pickups", "paying", "payments", "coffee", "where", "there", "three", "taken"]
_CUE = re.compile(r"\?|\b(when|where|what|whats|how|did|has|is|will|tell|any news|bainhira|neebe|oinsa|hira|saida|ka lae|ka seidauk|ona)\b", A)


def questions(text: str, offer: dict):
    qfix = [False]

    def fix(m):
        w = m.group(0)
        if w in QFIX:
            qfix[0] = True
            return QFIX[w]
        if len(w) >= 5 and w not in QKEEP:
            for k in QKEYS:
                if w != k and lev(w, k) <= 1:
                    qfix[0] = True
                    return k
        return w
    s = re.sub(r"[a-z]+", fix, re.sub(r"[“”\"]", " ", norm(text)))
    offer["qfix"] = qfix[0]
    clauses = [c.strip() for c in re.split(r"(?<=[.!;\n?])|,(?!\d)", s, flags=A) if c and c.strip()]
    found = set()
    osan_hira = bool(re.search(r"\bosan hira\b", s, A))
    unsure = bool(re.search(r"\b(not sure|dont know|la hatene|no idea)\b[^?]*\bhow much\b", s, A)) and "?" not in s
    if (re.search(r"\bhow much\b", s, A) and not unsure) or osan_hira or \
            (re.search(r"\bhira\b", s, A) and not re.search(r"\btuku hira\b", s, A) and not re.search(r"\bhira deit\b", s, A)) or \
            QW["payForPrice"].search(s):
        found.add("price")
    for c in clauses:
        if not QW["priceWord"].search(c) or offer["any"]:
            continue
        has_num = bool(re.search(r"\d", c))
        sell_w = bool(re.search(r"\b(fan|faan|sell|selling|sale|minimu|minimum|min|lowest|least)\b", c, A))
        if QW["priceStrong"].search(c) and not (has_num and not re.search(r"\?|what|whats|how much|hira", c, A)):
            found.add("price")
        elif not has_num and not sell_w:
            found.add("price")
    is_offer = offer["kg"] is not None or offer["ask"] is not None or offer["any"]

    def topic(rx):
        return any(rx.search(c) and _CUE.search(c) for c in clauses) if is_offer else bool(rx.search(s))
    if topic(QW["weather"]):
        found.add("weather")
    if topic(QW["pickup"]):
        found.add("pickup")
    if topic(QW["pay"]) and not (osan_hira and not re.search(r"\b(paid|selu|tama|transfer|receive)\b", s, A)):
        found.add("pay")
    if QW["helpStrong"].search(s) or (not found and QW["helpWeak"].search(s)):
        found.add("help")
    q = [t for t in QTOPICS if t in found]
    return q or None


ANYPAIR = [("saida", "deit"), ("hira", "deit"), ("ruma", "deit"), ("neebe", "deit"), ("hotu-hotu", "ok"), ("any", "price"), ("simu", "hotu")]
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힣]")
NUM_RE = re.compile(r"^\d*\.?\d+$", A)
TET_NUMW = ["sanulu", "ruanulu", "tolunulu", "haatnulu", "limanulu", "neennulu", "hitunulu", "ualunulu", "sianulu", "atus", "dolar",
            "sentavu", "sentavus", "sentavos", "centavos", "sen"]
EN_NUMW = ["ten", "twenty", "thirty", "forty", "fourty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "dollar", "dollars", "cents"]
GRADE_W = "(?:grade|grd|gr|quality|qualty|kualidade|kualidadi|kualitas|qualidade|grau|klase|class|kategoria|tipu|type)"
KNOWN_EXTRA = ["a", "b", "c", "of", "the", "and", "per", "is", "ok", "pls", "please", "obrigadu", "obrigada", "grade", "kualidade",
               "klase", "quality", "grau"]


def _fix2(x: float) -> float:
    return float(f"{x:.2f}")


def _num(w: str) -> float:
    v = float(w if not w.startswith(".") else "0" + w)
    return int(v) if v.is_integer() else v


def parse(text: str, expect: str | None = None) -> dict:
    t = re.sub(r"(\d)\s*,(\d{1,2})(?!\d)", r"\1.\2", norm(text), flags=A)
    t = re.sub(r"(\d)\s*/\s*(kgs?|kilos?|kilus?)\b", r"\1 per", t, flags=A)
    lb = {"tet": 0, "en": 0}
    for w in re.split(r"[^a-z-]+", t):
        if w in TET_NUMW:
            lb["tet"] += 1
        if w in EN_NUMW:
            lb["en"] += 1
    t = money(words2num(t))
    t = re.sub(r"(\d+(?:\.\d+)?)([a-z가-힣]+)", r"\1 \2", t)
    t = re.sub(r"\$\s*", " $ ", t, flags=A)
    # clock times and "at 9" are when/where, never a weight ("at the church at 9", "9am", "9:30")
    t = re.sub(r"\b\d{1,2}[:.]\d{2}\s*(?:am|pm)\b|\b\d{1,2}\s*(?:am|pm|o\W?clock)\b|\b\d{1,2}[:]\d{2}\b", " ", t, flags=A)
    t = re.sub(r"\b(?:at|by|around|before|after|until|till|tuku|oras|jam)\s+\d{1,2}(?![\d.,:])(?!\s*(?:kg|kgs|kilo|kilos|kilu|kilus|quilo|per|\$|dollars?|cents?|sacks?|bags?|saku))", " ", t, flags=A)
    toks = [re.sub(r"\.+$", "", x) for x in re.split(r"[^a-z0-9.$가-힣-]+", t)]
    toks = [x for x in toks if x]
    joined, i = [], 0
    while i < len(toks):
        two = toks[i] + (toks[i + 1] if i + 1 < len(toks) else "")
        if two in ("laimporta", "notbad", "soso"):
            joined.append(two)
            i += 2
        else:
            joined.append(toks[i])
            i += 1
    out = {"lang": None, "crop": None, "other": None, "kg": None, "grade": None, "ask": None, "any": False, "yes": False, "no": False,
           "fixes": [], "spans": {}, "hits": 0, "wordHits": 0, "letterGrade": False}
    score = {"tet": lb["tet"], "en": lb["en"]}
    letters, foreign = False, 0
    tags = []
    for w in joined:
        num = _num(w) if NUM_RE.match(w) else None
        hit = find(w) if num is None and w != "$" else None
        if num is None and w != "$" and not (hit and hit["k"] == "unit"):
            letters = True
        if hit and hit["k"] != "unit":
            out["wordHits"] += 1
        if w in YES or w in NO:
            out["wordHits"] += 1
        for lang, words in LANGW.items():
            if w in words or (hit and hit["fixed"] and hit["fixed"] in words):
                score[lang] += 1
        if w in FOREIGN:
            foreign += 1
        if hit:
            out["hits"] += 1
        tags.append({"w": w, "num": num, "hit": hit, "dollar": w == "$"})

    def add(k, w):
        out["spans"].setdefault(k, []).extend(w if isinstance(w, list) else [w])
    q = None
    units = sum(1 for x in tags if x["num"] is not None)

    def hk(tag, k):
        return bool(tag and tag["hit"] and tag["hit"]["k"] == k)
    for i, g in enumerate(tags):
        nx = tags[i + 1] if i + 1 < len(tags) else None
        pv = tags[i - 1] if i > 0 else None
        if g["w"] in YES:
            out["yes"] = True
            out["hits"] += 1
        if g["w"] in NO:
            out["no"] = True
            out["hits"] += 1
        if pv and any(pv["w"] == a and g["w"] == b for a, b in ANYPAIR):
            out["any"] = True
        if g["w"] == "grade" and nx and re.match(r"^[abc]$", nx["w"]):
            q = nx["w"].upper()
            add("grade", [g["w"], nx["w"]])
        if g["hit"]:
            k = g["hit"]["k"]
            if g["hit"]["fixed"]:
                out["fixes"].append(f"{g['w']} → {g['hit']['fixed']}")
            if k == "coffee":
                out["crop"] = "coffee"
                add("crop", g["w"])
            if k == "other":
                out["other"] = g["hit"]["fixed"] or g["w"]
            if k == "very":
                add("grade", g["w"])
            if k == "good" and not (pv and pv["w"] in ("not", "no", "la", "dia", "bondia")):
                q = "A"
                add("grade", g["w"])
            if k == "good" and pv and pv["w"] == "la":
                q = "C"
                add("grade", g["w"])
            if k == "mid":
                q = "B"
                add("grade", g["w"])
            if k == "bad":
                q = "B" if (pv and pv["w"] == "not") else "C"
                add("grade", g["w"])
            if k == "any":
                out["any"] = True
        if g["w"] in ("metan", "black"):
            few = (nx and nx["w"] in ("uitoan", "balun")) or (pv and pv["w"] in ("some", "few", "a"))
            many = (nx and nx["w"] in ("barak", "hotu")) or (pv and pv["w"] in ("lots", "many", "lot")) or \
                any(x["w"] in ("lots", "many") for x in tags[max(0, i - 2):i])
            q = "C" if many else "B" if few else (q or "B")
            add("grade", g["w"])
        if g["num"] is not None:
            n = g["num"]
            unit, cent = hk(nx, "unit"), hk(nx, "cent")
            dol = (pv and pv["dollar"]) or (nx and (nx["dollar"] or hk(nx, "dollar")))
            price_ctx = any(x["hit"] and x["hit"]["k"] in ("sell", "priceW") for x in tags[max(0, i - 3):i]) or hk(pv, "priceW")
            dec = "." in g["w"]
            unit_before = hk(pv, "unit") and not dec and n >= 5 and not hk(nx, "unit")
            near_coffee = any(x["hit"] and x["hit"]["k"] == "coffee" for x in tags[max(0, i - 3):i])
            if unit:
                if out["kg"] is None or near_coffee:
                    out["kg"] = n
                    add("kg", [g["w"], nx["w"]])
            elif unit_before and out["kg"] is None:
                out["kg"] = n
                add("kg", [pv["w"], g["w"]])
            elif cent:
                out["ask"] = _fix2(n / 100)
                add("ask", [g["w"], nx["w"]])
            elif dol:
                out["ask"] = n
                add("ask", [g["w"]])
            elif dec and n < 5:
                out["ask"] = n
                add("ask", [g["w"]])
            elif expect == "ask" and out["ask"] is None and n < 5:
                out["ask"] = n
                add("ask", [g["w"]])
            elif expect == "ask" and out["ask"] is None and 50 <= n < 500:
                out["ask"] = _fix2(n / 100)
                add("ask", [g["w"]])
            elif expect == "kg" and out["kg"] is None:
                out["kg"] = n
                add("kg", [g["w"]])
            elif price_ctx and 50 <= n < 500 and not dec and (out["kg"] is not None or
                                                              any(x["num"] is not None for x in tags[i + 1:])):
                out["ask"] = _fix2(n / 100)
                add("ask", [g["w"]])
            elif out["kg"] is None and n >= 5:
                out["kg"] = n
                add("kg", [g["w"]])
                out["fixes"].append(f"{g['w']} → {g['w']} kg (assumed)")
            elif price_ctx and 50 <= n < 500:
                out["ask"] = _fix2(n / 100)
                add("ask", [g["w"]])
            if out["kg"] is not None or out["ask"] is not None:
                out["hits"] += 1
    if q:
        out["grade"] = q
    raw = " " + re.sub(r"\s+", " ", re.sub(r"[,;:!()/]+", " ", text)) + " "
    m = re.search(GRADE_W + r"\s*[-:]?\s*([abcABC])(?![a-z])", raw, re.I | A) or \
        re.search(r"(?:^|\s)([abcABC])\s*-?\s*" + GRADE_W + r"\b", raw, re.I | A)
    if not m:
        m = re.search(r"(?:^|\s)([ABC])(?=\s|\.|$)", raw, A)
    if not m and (out["kg"] is not None or out["crop"] or out["ask"] is not None or expect == "grade"):
        m = re.search(r"(?:\d\s*(?:kg|kgs|kilo|kilos|kilu|kilus|quilo)|kafe|kopi|coffee|cafe)\s+([bc])(?=\s|\.|$)", raw, re.I | A) or \
            (re.search(r"^\s*([abc])\s*\.?\s*$", raw, re.I | A) if expect == "grade" else None)
    if m:
        out["grade"] = m.group(1).upper()
        out["hits"] += 1
        add("grade", m.group(1))
        out["letterGrade"] = True
    best = sorted(score.items(), key=lambda kv: -kv[1])[0]
    out["lang"] = best[0] if best[1] > 0 else None
    out["unknown"] = bool(CJK.search(text)) or (foreign >= 2 and foreign > score["tet"] + score["en"]) or \
        (letters and not out["wordHits"] and best[1] == 0 and not (expect and units))
    nums = units

    def known(w):
        return bool(re.match(r"^[\d.$]+$", w)) or w in YES or w in NO or w in FOREIGN or \
            any(w in L for L in LANGW.values()) or bool(find(w)) or w in KNOWN_EXTRA
    unknown_words = sum(1 for w in joined if not known(w))
    if out["unknown"]:
        out["sure"] = bool(CJK.search(text)) or foreign >= 2
    else:
        out["sure"] = not out["fixes"] and unknown_words == 0 and nums <= 2 and \
            (out["lang"] is not None or (bool(expect) and nums > 0 and not letters))
    if out["grade"] and not out["letterGrade"] and not out["crop"] and not out["other"] and out["kg"] is None and \
            out["ask"] is None and not re.search(r"\b(kualidade|quality|grade|grau)\b", norm(text), A):
        out["grade"] = None
    out["q"] = questions(text, out)
    if out["qfix"]:
        out["fixes"].append("question word spelling")
        out["sure"] = False
    if out["q"] and out["kg"] is None and out["ask"] is None and not out["any"] and not any(hk(x, "sell") for x in tags):
        out["crop"] = out["other"] = out["grade"] = None
        out["spans"] = {}
    if expect == "decide":
        yn = yes_no(text)
        out["yes"], out["no"] = yn == "yes", yn == "no"
        nt = norm(text)
        if yn and out["q"] and len(out["q"]) == 1 and out["q"][0] == "price" and not re.search(r"\?|how much|what|hira|saida|berapa", nt, A):
            out["q"] = None
        if yn and out["kg"] is None and out["ask"] is None and not out["q"]:
            out["sure"], out["unknown"] = True, False
            out["lang"] = "tet" if re.search(r"\b(lae|la|loos|los|sin|sim|diak|bele|labele|konkorda|seidauk|hein|keta|obrigadu|obrigada|"
                                             r"simu|fan|faan|hau|aseita|aceita|deit|maun|mana|folin)\b", nt, A) else "en"
    out["raw"] = text
    return out


def reading(p: dict, expect: str | None) -> dict:
    """The benchmark view of a parse (same fields as the hackathon tests), plus routing signals."""
    return {"lang": "unknown" if p["unknown"] else p["lang"], "crop": "coffee" if p["crop"] else ("other" if p["other"] else None),
            "kg": p["kg"], "ask": p["ask"], "any": p["any"], "grade": p["grade"],
            "yn": ("yes" if p["yes"] and not p["no"] else "no" if p["no"] else None) if expect == "decide" else None,
            "_sure": bool(p["sure"]), "_fixes": len(p["fixes"]), "_raw_lang": p["lang"], "_unknown": bool(p["unknown"])}


FIELDS = ["lang", "crop", "kg", "ask", "any", "grade", "yn"]


def route_v2(r: dict, m: dict | None) -> dict:
    """Routing v2 (hackathon ai/coffee/hybrid2.py): trust the rules engine on Tetum and when sure, the model on English and
    on declining other languages; fix the model's factor-of-10 number slips from the rules engine."""
    strip = {k: v for k, v in r.items() if not k.startswith("_")}
    if r.get("_sure"):
        return strip
    m = m or {}
    if m.get("lang") == "unknown" and r.get("lang") != "tet":
        return {**{f: None for f in FIELDS}, "lang": "unknown", "any": False}
    found = any(r.get(f) not in (None, False) for f in ("crop", "kg", "ask", "any", "yn"))
    if r.get("lang") == "tet" and found:
        out = dict(strip)
        if out.get("crop") is None and m.get("crop") and out.get("yn") is None:
            out["crop"] = m["crop"]
        return out
    out = dict(m) if m else dict(strip)
    for f in ("kg", "ask"):
        a, b = r.get(f), m.get(f)
        if a is not None and b is not None and a != b and b:
            if any(abs(a / b - k) < 1e-6 for k in (10, 100, 0.1, 0.01)):
                out[f] = a
    if out.get("lang") is None and r.get("lang"):
        out["lang"] = r["lang"]
    return out
