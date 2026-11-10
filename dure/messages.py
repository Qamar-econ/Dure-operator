"""Texts Dure sends to farmers, in English and Tetum.

A farmer gets replies in the language of their last message (the coffee reader tells Tetum from
English); buyers, drivers and the dashboard stay in English. Tetum wording follows the hackathon
demo and must be checked by a Tetum speaker before a pilot.
Placeholders are filled with str.format; money and dates arrive already formatted.
"""
from __future__ import annotations

EN = {
    # Plain, warm, short. One headline line, the facts on their own lines, then the one thing to do.
    "open": "Good morning! Dure {week} is open.{ref}\nSelling {crop}? Just tell me in your own words, e.g. '{example}'.\nOffers close {close}.",
    "open_ref": "\nPrice this week: about {p}/kg.",
    "welcome": "Welcome to Dure, {name}!\nWhen you have {crop} to sell, just text me, e.g. '{example}'.",
    "register": "Welcome to Dure! To join, reply with your name and village, e.g. 'REG Ana Belo, Hatugau'.",
    "help": "Dure sells your {crop} together with your neighbours.\nTo sell: '{example}'\nYour lots: STATUS\nPrice: PRICE\n"
            "Withdraw: CANCEL S-0412\nA price: YES or NO",
    "price_ref": "Price this week: about {p}/kg.\n",
    "price_none": "This week's price is not in yet.\n",
    "price": "{ref}{Crop} in this week's pool so far: {kg} kg.",
    "no_lots": "You have nothing listed right now. When you have {crop} to sell, just text me.",
    "nothing_confirm": "There's nothing waiting for an OK. Text STATUS to see your lots.",
    "draft_cancelled": "OK, I've dropped that. Nothing was saved.",
    "lot_not_found": "I can't find that lot. Text STATUS to see yours.",
    "withdrawn": "Done: {code} is withdrawn. No penalty.",
    "in_auction": "{code} is already in the auction. When the price comes, reply NO if you want to keep your {crop}.",
    "not_understood": "Sorry, I didn't catch that. To sell, try e.g. '{example}'. Or text HELP.",
    "unusual_price": "{bad}/kg looks far from this week's price (about {ref}/kg), so I left it out. "
                     "To set a minimum, reply e.g. 'EDIT S-0412 2.80'.",
    "too_large": "That looks like a lot! How much {crop} do you have? e.g. '300 kg' or '6 bags'.",
    "how_much": "How much {crop} do you have? e.g. '300 kg' or '6 bags'.",
    "ask_pickup": "Where should the truck collect it? Your village or a place nearby is fine.",
    "check": "Got it:\n{Crop} {kg} kg ({bags}){extra}\n{price}\nPickup: {pickup}\nReply OK to list it, or tell me what to change.",
    "check_dry": ", {dry}",
    "check_grade": ", grade {g}",
    "asking": "Your minimum: {p}/kg",
    "no_min": "No minimum price",
    "any_price": "Any price is fine",
    "saved_next": "Listed: lot {code}.\nThis week's pool is closed, so it goes into next week's auction.\nCANCEL {code} to withdraw.",
    "saved": "Listed: lot {code}.\nThis week's pool so far: {kg} kg.\nI'll text you the price after the auction. CANCEL {code} to withdraw.",
    "saved_photo": "\nIf you can, send one photo of your beans spread out, for a first look at the grade.",
    "no_price_waiting": "No price is waiting for you right now. Text STATUS to see your lots.",
    "auto_yes": "Sold: {code} at {p}/kg, at or above your minimum {ask}.\nAbout {est} for your lot.\nYour pickup code: {pin}. Give it to the driver.\nReply NO {code} by {t} if you no longer want to sell.",
    "vote_yes": "Sold: {code} at {p}/kg.\nYour pickup code: {pin}. Give it to the driver.\nI'll text you the pickup time.",
    "vote_no": "OK, {code} stays with you. No penalty, and you're free to sell elsewhere.{until}",
    "vote_no_until": "\nChanged your mind? Reply YES {code} before {t}.",
    "priced": "Auction result for {code}:\n{p}/kg for grade {g}\nAbout {est} for your lot\nReply YES to sell or NO to keep it, by {t}.",
    "unsold": "No buyer for {code} this time. It stays listed for the next auction. CANCEL {code} to withdraw.",
    "reminder": "Still there? {code} can sell at {p}/kg. Reply YES or NO. No reply means no.",
    "backfill": "Good news! A buyer can now take {code} at {p}/kg.\nReply YES within 90 min to sell, or NO to keep it.",
    "no_answer": "I didn't hear back, so {code} was not sold. No penalty.",
    "rejected": "{code} didn't pass the check at pickup ({why}), so it comes back to you.\nSample {sample} is kept if you want to dispute.",
    "inspected": "Checked at pickup:\n{code}: {kg} kg, grade {g}\n{p}/kg = {amount}\nPayment follows. Sample {sample}.",
    "cash_reported": "The driver says he paid you {amount} cash for {code}. Reply RECEIVED {code} if you got it, "
                     "or NOT RECEIVED {code}.",
    "paid": "Paid: {amount} for {code} by {method}.\nThank you for selling with Dure!",
    "suspended": "You can sell again from {date}.",
    "already_registered": "You're already with Dure. When you have {crop} to sell, just text me.",
    "only_crop": "This market buys {crop} only. Do you have any {crop} to sell?",
    "other_language": "Sorry, Dure reads Tetum and English. Try e.g. '{example}'.",
    "english_only": "Sorry, I can read English only for now. Please try in English, e.g. '{example}'.",
    "photo_graded": "First look at {code}: grade {g} ({conf}% sure).\nA person checks every sack at pickup; that grade decides the pay.",
    "photo_retake": "I can't read this photo ({why}). Could you send another? Daylight, close up, beans spread out.",
    "photo_roasted": "These beans look roasted. Dure buys unroasted parchment coffee. Please send a photo of those beans.",
    "photo_no_lot": "Thanks for the photo! First tell me what you're selling, e.g. '{example}', then send it again.",
    "q_price": "Price this week: about {p}/kg.",
    "q_price_none": "This week's price is not in yet. I'll text you.",
    "q_weather": "No weather news yet. I'll text you if rain is coming.",
    "q_pickup": "The pickup day is set once your group's sacks are sold. I'll text you.",
    "q_pay": "I'll text you as soon as your money is sent.",
    "q_help": "Dure sells your {crop} together with your neighbours. To sell, e.g. '{example}'. Ask me about price, pickup or pay.",
}

TET = {
    "open": "Dure {week} loke ona. Fan {crop} to'o {close}.{ref} Haruka hanesan '{example}'. AJUDA ba komandu.",
    "open_ref": " Folin referénsia ikus {p}/kg.",
    "welcome": "Bemvindu {name}. Ita rejistu ona iha Dure. Haruka saida mak ita hakarak fan, hanesan '{example}'.",
    "register": "Bemvindu ba Dure. Atu rejistu hatan: REG <ita-nia naran>, <suku>",
    "help": "Dure fan ita-nia {crop} hamutuk ho viziñu sira. Haruka hanesan '{example}'. Husu: folin, pickup, osan. "
            "STATUS, CANCEL S-0412, LOOS/LAE ba folin.",
    "price_ref": "Folin referénsia {p}/kg. ",
    "price_none": "Seidauk iha folin referénsia. ",
    "price": "{ref}{Crop} oferese semana ne'e: {kg} kg.",
    "no_lots": "Ita la iha lote nakloke. Haruka saida mak ita hakarak fan.",
    "nothing_confirm": "La iha buat ida atu konfirma. Haruka STATUS atu haree ita-nia lote.",
    "draft_cancelled": "Diak, kansela ona. La rai buat ida.",
    "lot_not_found": "La hetan lote. Haruka STATUS atu haree ita-nia lote.",
    "withdrawn": "{code} hasai ona. La iha multa.",
    "in_auction": "{code} tama ona leilaun. Hatan LAE bainhira ita simu folin atu rai ita-nia {crop}.",
    "not_understood": "Deskulpa, hau la komprende. Haruka hanesan '{example}' ka AJUDA.",
    "unusual_price": "{bad}/kg la normal (semana ne'e besik {ref}/kg). Ita-nia oferta la iha folin minimu; "
                     "haruka 'EDIT <lote> <folin>' atu tau.",
    "too_large": "Ne'e barak liu. {Crop} kilu hira? Hatan hanesan '40 kilu'.",
    "how_much": "{Crop} kilu hira? Hatan hanesan '40 kilu'.",
    "ask_pickup": "Kamioneta foti iha ne'ebé? Hatan ho ita-nia suku ka fatin ida.",
    "check": "Haree: {kg} kg {crop} ({bags}){extra}, {price}, pickup {pickup}. Hatan OK atu rai, ka haruka korresaun.",
    "check_dry": ", {dry}",
    "check_grade": ", grau {g} tuir ita",
    "asking": "folin minimu {p}/kg",
    "no_min": "la iha folin minimu",
    "any_price": "folin saida de'it",
    "saved_next": "Lote {code} rai ona ba leilaun semana oin (simu semana ne'e taka ona). Hatan CANCEL {code} atu hasai "
                  "antes leilaun.",
    "saved": "Lote {code} rai ona. {Crop} hotu semana ne'e: {kg} kg. Hatan CANCEL {code} atu hasai antes leilaun.",
    "saved_photo": " Haruka foto ida husi ita-nia kafé, habelar, atu hetan grau dahuluk.",
    "no_price_waiting": "La iha folin ida hein ita-nia resposta. Haruka STATUS atu haree ita-nia lote.",
    "vote_yes": "Konfirma {code} ho {p}/kg. Oras no kódigu pickup mai bainhira kamioneta iha ona. Ita-nia kódigu pickup: {pin}.",
    "vote_no": "Diak, {code} la fan. La iha multa. Ita livre atu fan iha fatin seluk.{until}",
    "vote_no_until": " Se ita la haruka LAE, hatan LOOS {code} antes {t}.",
    "priced": "{code}: folin di'ak liu {p}/kg ba grau {g}. Selu besik {est} se konfirma iha pickup. Hatan LOOS atu fan "
              "ka LAE atu rai. Prazu {t}.",
    "unsold": "Dala ne'e la iha sosa-na'in ba {code}. Nia hela ba leilaun tuir mai. Hatan CANCEL {code} atu hasai.",
    "reminder": "Hanoin: hatan LOOS ka LAE ba {code} ho {p}/kg. La hatan katak LAE.",
    "backfill": "Notísia di'ak: sosa-na'in ida bele sosa {code} ho {p}/kg. Hatan LOOS iha minutu 90 nia laran atu fan, ka LAE.",
    "no_answer": "La iha resposta ba {code}, entaun la fan. La iha multa.",
    "rejected": "{code} la liu verifikasaun ({why}). Fó fila fali. Amostra {sample} rai hela se ita la konkorda.",
    "inspected": "{code} verifika ona: {kg} kg, grau {g}. Selu {amount} ({p}/kg). Osan mai tuir mai. Amostra {sample}.",
    "cash_reported": "Kondutór dehan nia selu ona ita {amount} osan-mean ba {code}. Hatan RECEIVED {code} se ita simu, "
                     "ka NOT RECEIVED {code}.",
    "paid": "Selu ona {amount} ba {code} liu husi {method}. Obrigadu tanba fan ho Dure.",
    "suspended": "Ita bele fan fali husi {date}.",
    "already_registered": "Ita rejistu ona. Haruka saida mak ita hakarak fan.",
    "only_crop": "Merkadu ne'e sosa {crop} de'it. Ita iha {crop} atu fan?",
    "other_language": "Deskulpa, Dure lee Tetun no Inglés. Haruka hanesan '{example}'.",
    "photo_graded": "Foto {code}: haree dahuluk grau {g} ({conf}%). Ema ida haree saku hotu iha pickup; grau ne'e mak final.",
    "photo_retake": "La bele fó grau ba foto ne'e ({why}). Favór haruka foto seluk: naroman, besik, kafé habelar.",
    "photo_roasted": "Kafé ne'e sona ona. Dure sosa kafé pergaminhu ka matak. Favór haruka foto kafé ne'e.",
    "photo_no_lot": "Obrigadu ba foto. Uluk haruka saida mak ita fan, hanesan '{example}', depois haruka foto.",
    "q_price": "Folin {crop} ohin: {p}/kg folin referénsia.",
    "q_price_none": "Folin {crop} ohin nian seidauk iha. Ami haruka SMS.",
    "q_weather": "Seidauk iha informasaun tempu. Ami haruka SMS se udan atu mai.",
    "q_pickup": "Loron pickup sei hatene bainhira grupu nia saku fan ona. Ami haruka SMS.",
    "q_pay": "Ami haruka SMS bainhira osan haruka ona.",
    "q_help": "Dure fan ita-nia {crop} hamutuk ho viziñu sira. Haruka hanesan '{example}'. Husu 'folin', 'pickup', 'osan'.",
}

WHY_TET = {"too dark": "nakukun liu", "too blurry": "la moos", "no coffee beans recognised": "la haree kafé"}
CROP_TET = {"coffee": "kafé", "soybean": "soya"}
TEXTS = {"en": EN, "tet": TET}


def text(lang: str, key: str, **kw) -> str:
    t = TEXTS.get(lang, EN).get(key) or EN[key]
    crop = kw.get("crop", "")
    if lang == "tet" and crop:
        kw["crop"] = CROP_TET.get(crop, crop)
    if "crop" in kw:
        kw["Crop"] = kw["crop"][:1].upper() + kw["crop"][1:]
    if lang == "tet" and "why" in kw:
        kw["why"] = WHY_TET.get(kw["why"], kw["why"])
    return t.format(**kw)
