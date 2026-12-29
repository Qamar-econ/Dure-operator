"""English: the words Dure's answer check reads, and the lines Dure adds itself.

A language pack holds what is language-specific in grounded answers (dure/ai/converse.py). The facts stay in
English (talk.py, knowledge.py); the Small AI writes the reply in the farmer's language and the check compares it with
the facts through CANON (a day word in the reply's language -> the English day word in the facts). Numbers, prices
and names are the same in every language. To add a language copy this file to <code>.py (the code the rules engine
and settings use: en, tet, hi, sw ...), translate every list and line, have a native speaker check it, and see
docs/LANGUAGES.md for the rest (fixed texts, reading, training data, the switch in settings).
"""
from __future__ import annotations

import re

CODE = "en"
NAME = "English"
STYLE = "plain English"          # goes into rule 4 of the answer prompt

DAYS = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
MONTHS = r"january|february|march|april|may|june|july|august|september|october|november|december"
WHEN = re.compile(rf"\b({DAYS}|{MONTHS}|today|tonight|tomorrow|yesterday|next week|last week|this morning|this evening)\b", re.I)
# a claim that something was done: actions are reported only by Dure's own texts, after the code did them
ACTION = re.compile(r"\b(i|we|dure)\s*('ve| have| has| had)?\s*(just\s+|already\s+|now\s+)?(changed|cancell?ed|withdrawn|updated|"
                    r"sent|paid|booked|added|registered|saved|moved|passed|forwarded|refunded|fixed|told|informed|"
                    r"removed|lowered|raised|reserved|called)\b", re.I)
PROMISE = re.compile(r"\b(promise\w*|guarantee\w*|refund\w*|compensat\w*|for sure you will|definitely (get|be paid|sell))\b", re.I)
FORECAST = re.compile(r"\bprices?\s+(will|is going to|are going to|should|must)\s+(go up|go down|rise|fall|drop|increase|decrease|"
                      r"be higher|be lower|improve)\b", re.I)
OFFICER = re.compile(r"\bofficer\b.{0,25}\b(will|is going to|shall)\s+(call|reply|phone|contact|text)\b", re.I)
LOTCODE = re.compile(r"\b[SB]-?\d{3,5}\b")
BAD = re.compile(r"\b(as an ai|language model|i am an ai|http|www\.|insert|placeholder)\b|[\[\]{}<>]", re.I)
CAP_OK = {"I", "Dure", "YES", "NO", "NEXT", "HELP", "OK", "SMS", "REG", "A", "B", "C", "Grade", "Thank", "Thanks", "Sorry",
          "Please", "Good", "Your", "You", "The", "This", "That", "It", "If", "When", "We", "Yes", "No"}
# common words that start a sentence or come before a comma, not names
COMMON = set("however also sorry yes no okay ok well so but and please thanks thank hello hi dear good great sure "
             "unfortunately first then now today tomorrow next last right fine alright of course i'm i'll i've i'd "
             "don't can't won't it's that's there's let's you're we're they're".split())
# admitting a mistake Dure's records do not show, or offering to look into something: both are for the officer
# v6 wrote about the farmer in the third person ("The farmer should cover the sacks") to the farmer himself
THIRD = re.compile(r"\bthe (farmer|seller|user)('s)?\b", re.I)
ADMIT = re.compile(r"\b((i|we) (made|have made) a mistake|my mistake|our mistake|our fault|my fault|sorry for the (mistake|error)|"
                   r"let me (check|look|find out|see)|i('ll| will) (check|look into|find out|ask)|we('ll| will) (check|look into))\b", re.I)
# lines Dure adds itself after the Small AI's reply (the reply never promises them)
HANDOFF_TAIL = "I've passed the rest of your message to the Dure officer, who will reply soon."
COMPLAINT_TAIL = "I've passed your message to the Dure officer, who will call you by tomorrow. You don't need to send it again."
GENERIC = {"coffee", "dure", "your", "farmer", "farmers", "about", "week", "this", "they", "them", "their", "will", "just",
           "text", "tell", "please", "also", "only"}

# a day or time word in this language -> the English word used in the facts (English maps to itself)
CANON: dict[str, str] = {}
