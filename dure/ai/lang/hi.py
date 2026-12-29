"""Hindi, written in Latin letters as most people type SMS ("aaj truck kab aayega?"). DRAFT: not yet checked by a
Hindi speaker, and not listed in ai.converse_languages, so no farmer gets a Small AI answer in Hindi until it is.
Hindi in Devanagari needs Unicode SMS (70 characters a part instead of 160): see docs/LANGUAGES.md.
"""
from __future__ import annotations

import re

from .en import BAD, CAP_OK as _EN_CAP, COMMON as _EN_COMMON, GENERIC, LOTCODE  # noqa: F401  (the same in every language)

CODE = "hi"
NAME = "Hindi written in Latin letters (as people type SMS)"
STYLE = "simple Hindi in Latin letters, the way farmers text"

DAYS = (r"somvar|mangalvar|budhvar|guruvar|brihaspativar|shukravar|shanivar|ravivar|"
        r"monday|tuesday|wednesday|thursday|friday|saturday|sunday")
MONTHS = (r"january|february|march|april|may|june|july|august|september|october|november|december|"
          r"janvari|farvari|march|aprail|mai|joon|julai|agast|sitambar|aktubar|navambar|disambar")
WHEN = re.compile(rf"\b({DAYS}|{MONTHS}|aaj|aj|kal|parson|agle hafte|pichhle hafte|aaj subah|aaj shaam|"
                  r"today|tomorrow|yesterday|next week|last week)\b", re.I)
# "kal" is both yesterday and tomorrow: either may be in the facts
CANON = {"somvar": "monday", "mangalvar": "tuesday", "budhvar": "wednesday", "guruvar": "thursday",
         "brihaspativar": "thursday", "shukravar": "friday", "shanivar": "saturday", "ravivar": "sunday",
         "aaj": "today", "aj": "today", "aaj subah": "this morning", "aaj shaam": "this evening",
         "kal": ("tomorrow", "yesterday"), "agle hafte": "next week", "pichhle hafte": "last week",
         "janvari": "january", "farvari": "february", "aprail": "april", "mai": "may", "joon": "june",
         "julai": "july", "agast": "august", "sitambar": "september", "aktubar": "october", "navambar": "november",
         "disambar": "december"}

ACTION = re.compile(r"\b(maine|humne|hamne|dure ne)\b.{0,40}\b(badal diya|badal di|cancel kar diya|hata diya|bhej diya|"
                    r"bhej diye|bhej di|de diya|de diye|book kar diya|jod diya|save kar diya|kam kar diya|badha diya|"
                    r"changed|cancelled|sent|paid)\b", re.I)
PROMISE = re.compile(r"\b(vaada|vada|wada|waada|guarantee|pakka milega|zaroor milega|zarur milega|refund|muavza|promise)\b", re.I)
FORECAST = re.compile(r"\b(daam|dam|bhav|keemat|kimat|price)\b.{0,25}\b(badhega|badhenge|girega|girenge|kam hoga|"
                      r"zyada hoga|upar jayega|neeche jayega|will go up|will go down)\b", re.I)
OFFICER = re.compile(r"\bofficer\b.{0,30}\b(call karenge|phone karenge|jawab denge|sampark karenge|will call)\b", re.I)
CAP_OK = {"I", "Dure", "YES", "NO", "NEXT", "HELP", "OK", "SMS", "REG", "A", "B", "C", "Grade", "Namaste", "Ji", "Aap",
          "Aapka", "Aapki", "Aapke", "Dhanyavaad", "Shukriya", "Haan", "Nahin", "Nahi", "Kripya", "Maaf", "Achha", "Theek"} | _EN_CAP
COMMON = set("haan han nahin nahi ji aap aapka aapki aapke theek thik hai dhanyavaad dhanyawad shukriya namaste kripya "
             "lekin aur toh to abhi bas achha accha maaf kijiye sab yeh ye woh wo agar jab tab phir fir".split()) | _EN_COMMON
# (farmers and the model mix English into Hindi SMS: "Yes", "I'll" are not names)
THIRD = re.compile(r"\b(yeh|ye|is|us) kisan\b|\bkisan ko chahiye\b|\bkisan ne\b", re.I)
ADMIT = re.compile(r"\b(galti ho gayi|galti hui|meri galti|hamari galti|humari galti|main check kar|main dekh(ta|ti) hoon|"
                   r"main pata kar|hum check kar)\w*", re.I)

HANDOFF_TAIL = "Aapke sandesh ka baaki hissa maine Dure officer ko bhej diya hai, woh jaldi jawab denge."
COMPLAINT_TAIL = ("Aapka sandesh Dure officer ko bhej diya gaya hai, woh kal tak aapko call karenge. "
                  "Dobara bhejne ki zaroorat nahin.")
