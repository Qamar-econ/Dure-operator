"""Texts Dure sends to farmers, in English and Tetum.

A farmer gets replies in the language of their last message (the coffee reader tells Tetum from
English); buyers, drivers and the dashboard stay in English. Tetum wording follows the hackathon
demo and must be checked by a Tetum speaker before a pilot.
Placeholders are filled with str.format; money and dates arrive already formatted.
"""
from __future__ import annotations

EN = {
    # Written for a person, not a system: no lot codes, the facts a farmer cares about (grade, kg, price, when and
    # where), one clear thing to do, and a friendly tone. {lot} is "your 40 kg of grade B coffee" (Market.tr).
    "open": "Good morning! A new Dure pool is open until {close}.{ref}\n\nHave coffee to sell? Just tell me, e.g. '{example}'.",
    "open_ref": "\n\nLast week's price: about {p}/kg.",
    "welcome": "Welcome to Dure, {name}!\n\nWhen you have {crop} to sell, just text me how much, e.g. '{example}'.\n\nAsk me anything about prices, pickup or payment.",
    "register": "Welcome to Dure! To join, reply with your name and village, e.g. 'REG Ana Belo, Hatugau'.",
    "help": "Dure can help with:\n1 Sell coffee\n2 Today's price\n3 My offer\n4 Pickup\n5 Payment\n6 Weather for drying\n7 Coffee care\n8 Talk to the Dure officer\n\nReply with a number.",
    "menu_sell": "To sell, tell me how much you have, e.g. '{example}'.\n\nYou can add your lowest price, e.g. '150 kg min 2.80'. If you don't, any fair price is fine.",
    "handoff": "Thanks. I can't answer that myself, so I've passed it to the Dure officer, who will reply soon.\n\nReply HELP to see what I can answer right away.",
    "price_ref": "Price this week: about {p}/kg.\n",
    "price_none": "This week's price is not in yet.\n",
    "price": "{ref}This week's pool so far: {kg} kg.",
    "no_lots": "You have no coffee on offer right now. When you're ready, just tell me how much you have.",
    "nothing_confirm": "There's nothing waiting for your OK right now.",
    "draft_cancelled": "OK, I've dropped that. Nothing was saved.",
    "lot_not_found": "I can't find that coffee on offer. Ask me 'what about my coffee?' to see where it stands.",
    "withdrawn": "Done: {lot} is out of the pool. No penalty.",
    "in_auction": "{Lot} is already with the buyers. When the price comes, just reply NO if you'd rather keep it.",
    "not_understood": "Sorry, I didn't understand that.\n\nReply HELP to see what I can do, or tell me how much coffee you have, e.g. '{example}'.",
    "unusual_price": "{bad}/kg is far from this week's market (about {ref}/kg), so I left the minimum out. Tell me another minimum if you want one, e.g. 'minimum 2.80'.",
    "too_large": "That's a lot of coffee! How much do you have, roughly? e.g. '300 kg' or '6 bags'.",
    "how_much": "Great! How much coffee do you have? e.g. '300 kg' or '6 bags'.",
    "ask_pickup": "Where should the truck collect it? Your village or a place nearby is fine.",
    "check": "Let me check I have it right:\n\n{kg} kg of {crop} ({bags}){extra}\n{price}\nPickup at {pickup}\n\n{tip}Reply YES to put it in the pool, or tell me what to change.",
    "check_dry": ", {dry}",
    "check_grade": ", grade {g} as you described it",
    "asking": "Your minimum: {p}/kg",
    "no_min": "No minimum price",
    "any_price": "Any price is fine",
    "saved_next": "Thank you! {Lot} is in next week's pool.\n(This week's has closed.)\n\nI'll text you when buyers bid.",
    "saved": "Thank you! {Lot} is in this week's pool{others}.\n\nBuyers bid {bid}.\nI'll text you the best price.",
    "saved_photo": "\n\nPlease send a photo of your green beans:\n- close up, beans filling the picture\n- in daylight\nBuyers get a first look at the grade.",
    "no_price_waiting": "There's no price waiting for your answer right now.",
    "auto_yes": "Good news: {lot} sold at {p}/kg.\nThat's at or above your minimum of {ask}: about {est} in total.\n\nYour pickup code: {pin}\nShow it to the driver.\n\nChanged your mind? Reply NO by {t}. A NO after an automatic sale lowers your record a little.",
    "vote_no_auto": "OK, you keep {lot}.\n\nIt had already sold at your minimum, so your record goes down a little (-{pen}). Set a minimum you are happy to sell at, and it won't happen again.",
    "vote_yes": "Sold! {Lot} at {p}/kg.\n\nYour pickup code: {pin}\nShow it to the driver.\n\nI'll text you the pickup time.",
    "vote_no": "OK, you keep {lot}.\nNo penalty, and you're free to sell it anywhere.{until}",
    "sold_final": "{Lot} is already sold and the buyer is counting on it, so it can't be cancelled by SMS now.\n\nIf something is really wrong, reply HELP and choose 8 to talk to the Dure officer.",
    "vote_no_until": "\n\nChanged your mind? Reply YES before {t}.",
    "priced": "The auction is done.\nBuyers offered {p}/kg for {lot}: about {est} in total.\n\nReply YES to sell or NO to keep it.\nAnswer by {t}.",
    "weekend": "Dure is closed on Saturdays and Sundays. We have your message and will answer it on {when}. Nothing is lost.",
    "weekend_buyer": "Dure is closed on Saturdays and Sundays. Please send this again on {when}.",
    "unsold": "No buyer took {lot} this time. {why}\n\nReply NEXT to put it in the next pool, ahead of the line. Or keep it: it's yours.",
    "carried": "Done: {lot} goes into the next pool, ahead of the line.\n\nYour minimum stays {ask}. The check at pickup confirms the grade.",
    "carry_none": "There's no unsold coffee of yours to move. To sell more, tell me how much, e.g. '{example}'.",
    "carry_once": "That coffee already had its second try, so I can't move it again. To offer it once more, tell me how much you have.",
    "reminder": "Just checking: buyers offered {p}/kg for {lot}.\n\nReply YES to sell or NO to keep it.\nNo reply means you keep it.",
    "backfill": "Good news! A buyer can still take {lot} at {p}/kg.\n\nReply YES within 90 minutes to sell, or NO to keep it.",
    "no_answer": "I didn't hear back, so {lot} was not sold and stays with you.\nNo penalty.",
    "rejected": "{Lot} didn't pass the check at pickup ({why}), so it comes back to you.\n\nA sealed sample is kept. To have it re-checked, reply 'I want a re-check'.",
    "inspected": "{Lot} was checked at pickup: {kg} kg, grade {g}.\n\n{p}/kg = {amount} for you.\nPayment follows soon.",
    "cash_reported": "The driver says he paid you {amount} in cash for {lot}.\n\nReply RECEIVED if you got it, or NOT RECEIVED if you didn't.",
    "min_high": "About {lot}: your minimum is {ask}/kg. This week buyers are likely to pay {low}-{high}/kg, so it may not sell.\n\nTo lower it, reply e.g. 'minimum 2.70' before {close}. Or keep it: that's fine too.",
    "partly_sold": "Buyers took {sold} kg of your coffee this week. The other {rest} kg did not sell: everyone sells in turns, and the turns ran out.\n\nReply NEXT to put the rest in the next pool, ahead of the line.",
    "missed_pickup": "The truck came for {lot}, but nobody was there with the coffee, so it was not collected.\n\nIt counts as a missed pickup on your record. If something went wrong, tell me and the Dure officer will call you.",
    "unpicked_released": "{Lot} was not collected this cycle, so this sale is cancelled and the coffee is yours again.\n\nIt is not marked against your record. To sell it, tell me how much you have, e.g. '{example}'.",
    "paid": "Paid: {amount} for {lot}, by {method}.\nThank you for selling with Dure!",
    "suspended": "You can sell with Dure again from {date}.",
    "already_registered": "You're already with Dure. When you have {crop} to sell, just text me how much.",
    "only_crop": "Dure only buys coffee for now, sorry. Do you have any coffee to sell?",
    "other_language": "Sorry, Dure reads Tetum and English. Try e.g. '{example}'.",
    "english_only": "Sorry, I can only read English for now. Please write in English, e.g. '{example}'.",
    "photo_graded": "Thanks for the photo! It looks like grade {g} ({conf}% sure).\n\nThat's a first look for buyers. A person checks every sack at pickup, and that decides the pay.",
    "photo_retake": "I couldn't read this photo ({why}).\n\nCould you send another?\n- green beans only\n- close up, beans filling the picture\n- in daylight",
    "photo_roasted": "These beans look roasted. Dure buys unroasted coffee.\n\nCould you send a close-up of your green beans?",
    "photo_kept": "Thanks for the photo! It's saved with your coffee.\n\nA person checks every sack at pickup, and that decides the pay.",
    "photo_ask": "One more thing: please send a photo of the green beans you're selling.\n- close up, beans filling the picture\n- in daylight\n\nBuyers trust what they can see.",
    "photo_no_lot": "Thanks for the photo!\n\nFirst tell me how much coffee you're selling, e.g. '{example}'. Then send the photo again.",
    "followup": "I'm sorry about {what}.\n\nI've passed your message to the Dure officer, who will call you by tomorrow. You don't need to send it again.",
    "which_lot": "Which coffee do you mean?\n{options}\nReply with the number.",
    "updated": "Done. Your coffee on offer is now {kg} kg{ask}.",
    "no_change": "{Lot} can't be changed any more: it's already with the buyers.",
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
            "STATUS, CANCEL, LOOS/LAE ba folin.",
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
    "check": "Haree:\n\n{kg} kg {crop} ({bags}){extra}\n{price}\npickup {pickup}\n\nHatan OK atu rai, ka haruka korresaun.",
    "check_dry": ", {dry}",
    "check_grade": ", grau {g} tuir ita",
    "asking": "folin minimu {p}/kg",
    "no_min": "la iha folin minimu",
    "any_price": "folin saida de'it",
    "saved_next": "Lote {code} rai ona ba leilaun semana oin (simu semana ne'e taka ona). Hatan CANCEL {code} atu hasai "
                  "antes leilaun.",
    "saved": "Lote {code} rai ona.\n{Crop} hotu semana ne'e: {kg} kg.\n\nHatan CANCEL {code} atu hasai antes leilaun.",
    "saved_photo": "\n\nFavor haruka foto ida husi ita-nia kafé, habelar iha naroman, atu hetan grau dahuluk.",
    "no_price_waiting": "La iha folin ida hein ita-nia resposta. Haruka STATUS atu haree ita-nia lote.",
    "vote_yes": "Konfirma {code} ho {p}/kg.\n\nIta-nia kodigu pickup: {pin}\n\nOras pickup mai bainhira kamioneta iha ona.",
    "vote_no": "Diak, {code} la fan.\nLa iha multa. Ita livre atu fan iha fatin seluk.{until}",
    "vote_no_until": " Se ita la haruka LAE, hatan LOOS {code} antes {t}.",
    "priced": "{code}: folin di'ak liu {p}/kg ba grau {g}.\nSelu besik {est} se konfirma iha pickup.\n\nHatan LOOS atu fan "
              "ka LAE atu rai.\nPrazu {t}.",
    "unsold": "Dala ne'e la iha sosa-na'in ba {code}.\n\nKafé ne'e fila ba ita. Atu tama leilaun tuir mai, haruka fali oferta bainhira pool foun loke.",
    "reminder": "Hanoin: hatan LOOS ka LAE ba {code} ho {p}/kg. La hatan katak LAE.",
    "backfill": "Notisia di'ak: sosa-na'in ida bele sosa {code} ho {p}/kg. Hatan LOOS iha minutu 90 nia laran atu fan, ka LAE.",
    "no_answer": "La iha resposta ba {code}, entaun la fan. La iha multa.",
    "rejected": "{code} la liu verifikasaun ({why}). Fo fila fali. Amostra {sample} rai hela se ita la konkorda.",
    "inspected": "{code} verifika ona: {kg} kg, grau {g}.\n\nSelu {amount} ({p}/kg).\nOsan mai tuir mai. Amostra {sample}.",
    "cash_reported": "Kondutor dehan nia selu ona ita {amount} osan-mean ba {code}. Hatan RECEIVED {code} se ita simu, "
                     "ka NOT RECEIVED {code}.",
    "paid": "Selu ona {amount} ba {code} liu husi {method}. Obrigadu tanba fan ho Dure.",
    "suspended": "Ita bele fan fali husi {date}.",
    "already_registered": "Ita rejistu ona. Haruka saida mak ita hakarak fan.",
    "only_crop": "Merkadu ne'e sosa {crop} de'it. Ita iha {crop} atu fan?",
    "other_language": "Deskulpa, Dure lee Tetun no Inglés. Haruka hanesan '{example}'.",
    "photo_graded": "Foto {code}: haree dahuluk grau {g} ({conf}%). Ema ida haree saku hotu iha pickup; grau ne'e mak final.",
    "photo_retake": "La bele fo grau ba foto ne'e ({why}). Favor haruka foto seluk: naroman, besik, kafé habelar.",
    "photo_roasted": "Kafé ne'e sona ona. Dure sosa kafé pergaminhu ka matak. Favor haruka foto kafé ne'e.",
    "photo_kept": "Obrigadu ba foto. Rai ona ho ita-nia kafé.\n\nEma ida haree saku hotu iha pickup.",
    "photo_ask": "Favor haruka foto ida husi kafé ne'ebé ita fan.\n\nHabelar iha tapete, iha naroman, besik.",
    "photo_no_lot": "Obrigadu ba foto. Uluk haruka saida mak ita fan, hanesan '{example}', depois haruka foto.",
    "q_price": "Folin {crop} ohin: {p}/kg folin referénsia.",
    "q_price_none": "Folin {crop} ohin nian seidauk iha. Ami haruka SMS.",
    "q_weather": "Seidauk iha informasaun tempu. Ami haruka SMS se udan atu mai.",
    "q_pickup": "Loron pickup sei hatene bainhira grupu nia saku fan ona. Ami haruka SMS.",
    "q_pay": "Ami haruka SMS bainhira osan haruka ona.",
    "q_help": "Dure fan ita-nia {crop} hamutuk ho viziñu sira. Haruka hanesan '{example}'. Husu 'folin', 'pickup', 'osan'.",
}

WHY_TET = {"too dark": "nakukun liu", "too blurry": "la moos", "no coffee beans recognised": "la haree kafé"}
CROP_TET = {"coffee": "kafé"}           # a new crop adds its Tetum name here
TEXTS = {"en": EN, "tet": TET}


def text(lang: str, key: str, **kw) -> str:
    t = TEXTS.get(lang, EN).get(key) or EN[key]
    crop = kw.get("crop", "")
    if lang == "tet" and crop:
        kw["crop"] = CROP_TET.get(crop, crop)
    if "crop" in kw:
        kw["Crop"] = kw["crop"][:1].upper() + kw["crop"][1:]
    if "lot" in kw:
        kw["Lot"] = kw["lot"][:1].upper() + kw["lot"][1:]
    if lang == "tet" and "why" in kw:
        kw["why"] = WHY_TET.get(kw["why"], kw["why"])
    return t.format(**kw)
