"""Texts Dure sends to farmers, in English and Tetum.

A farmer gets replies in the language of their last message (the coffee reader tells Tetum from
English); buyers, drivers and the dashboard stay in English. Tetum wording follows the hackathon
demo and must be checked by a Tetum speaker before a pilot.
Placeholders are filled with str.format; money and dates arrive already formatted.
"""
from __future__ import annotations

EN = {
    "open": "Dure {week} open. Sell {crop} until {close}.{ref} Text e.g. '{example}'. HELP for commands.",
    "open_ref": " Last reference price {p}/kg.",
    "welcome": "Welcome {name}. You are registered with Dure. Text what you want to sell, e.g. '{example}'.",
    "register": "Welcome to Dure. To register reply: REG <your name>, <village>",
    "help": "Dure: text what you sell (e.g. '{example}'). STATUS, PRICE, CANCEL S-0412, YES/NO to a price, "
            "DISPUTE S-0412 <reason>.",
    "price_ref": "Reference price {p}/kg. ",
    "price_none": "No reference price yet. ",
    "price": "{ref}{Crop} offered this week: {kg} kg.",
    "no_lots": "You have no open lots. Text what you want to sell.",
    "nothing_confirm": "Nothing to confirm. Text STATUS to see your lots.",
    "draft_cancelled": "OK, cancelled. Nothing was saved.",
    "lot_not_found": "Lot not found. Text STATUS to see your lots.",
    "withdrawn": "{code} withdrawn. No penalty.",
    "in_auction": "{code} is already in the auction. Reply NO when you get the price to keep your {crop}.",
    "not_understood": "Sorry, I did not understand. Text e.g. '{example}' or HELP.",
    "unusual_price": "{bad}/kg looks unusual (this week about {ref}/kg). Your offer has no minimum price; "
                     "send 'EDIT <lot> <price>' to set one.",
    "too_large": "That amount looks too large. How much {crop}? Reply e.g. '300 kg'.",
    "how_much": "How much {crop}? Reply e.g. '300 kg'.",
    "ask_pickup": "Where should the truck pick up? Reply with your village or a landmark.",
    "check": "Check: {kg} kg {crop} ({bags}){extra}, {price}, pickup {pickup}. Reply OK to save, or send corrections.",
    "check_dry": ", {dry}",
    "check_grade": ", grade {g} by your word",
    "asking": "asking {p}/kg",
    "no_min": "no minimum price",
    "any_price": "any price",
    "saved_next": "Lot {code} saved for next week's auction (this week's intake is closed). Reply CANCEL {code} "
                  "to withdraw any time before the auction.",
    "saved": "Lot {code} saved. Total {crop} offered this week: {kg} kg. Reply CANCEL {code} to withdraw any time "
             "before the auction.",
    "saved_photo": " Send one photo of your beans, spread out, for a first grade.",
    "no_price_waiting": "No price is waiting for your answer. Text STATUS to see your lots.",
    "vote_yes": "Confirmed {code} at {p}/kg. Pickup time and code follow once a truck is booked. Your pickup code is {pin}.",
    "vote_no": "OK, {code} is not sold. No penalty. You are free to sell elsewhere.{until}",
    "vote_no_until": " If you did not send NO, reply YES {code} before {t}.",
    "priced": "{code}: best price {p}/kg for grade {g}. Est. pay {est} if confirmed at pickup. Reply YES to sell or "
              "NO to keep. Deadline {t}.",
    "unsold": "No buyer for {code} this time. It stays listed for the next auction. Reply CANCEL {code} to withdraw.",
    "reminder": "Reminder: reply YES or NO for {code} at {p}/kg. No answer means NO.",
    "backfill": "Good news: a buyer can now take {code} at {p}/kg. Reply YES within 90 min to sell, or NO to keep it.",
    "no_answer": "No answer for {code}, so it was not sold. No penalty.",
    "rejected": "{code} did not pass intake ({why}). It is returned. Sample {sample} is kept if you dispute.",
    "inspected": "{code} checked: {kg} kg, grade {g}. Pay {amount} ({p}/kg). Payment follows. Sample {sample}.",
    "cash_reported": "The driver reports paying you {amount} cash for {code}. Reply RECEIVED {code} if you got it, "
                     "or NOT RECEIVED {code}.",
    "paid": "Paid {amount} for {code} by {method}. Thank you for selling with Dure.",
    "suspended": "You can sell again from {date}.",
    "already_registered": "You are already registered. Text what you want to sell.",
    "only_crop": "This market buys {crop} only. Any {crop} to sell?",
    "other_language": "Sorry, Dure reads Tetum and English. Text e.g. '{example}'.",
    "english_only": "Sorry, Dure reads English only for now. Please text in English, e.g. '{example}'.",
    "photo_graded": "Photo of {code}: first look grade {g} ({conf}%). A person checks every sack at pickup; that grade is final.",
    "photo_retake": "Can't grade this photo ({why}). Please send another: daylight, close up, beans spread out.",
    "photo_roasted": "These beans look roasted. Dure buys unroasted parchment coffee. Please send a photo of those beans.",
    "photo_no_lot": "Thanks for the photo. First text what you sell, e.g. '{example}', then send the photo.",
    "q_price": "{Crop} today: {p}/kg reference price.",
    "q_price_none": "Today's {crop} price is not in yet. We will text you.",
    "q_weather": "No weather update yet. We will text you if rain is coming.",
    "q_pickup": "Pickup day is set when your group's sacks are sold. We will text you.",
    "q_pay": "We will text you as soon as your money is sent.",
    "q_help": "Dure sells your {crop} with your neighbours. Text e.g. '{example}'. Ask 'price', 'pickup', 'paid'.",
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
