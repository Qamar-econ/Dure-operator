package org.dure.relay

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony

/** Stores every incoming SMS (long messages arrive in parts and are joined here). */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        val parts = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
        val bySender = LinkedHashMap<String, StringBuilder>()
        var ts = System.currentTimeMillis()
        for (p in parts) {
            val from = p.displayOriginatingAddress ?: continue
            bySender.getOrPut(from) { StringBuilder() }.append(p.displayMessageBody ?: "")
            ts = p.timestampMillis
        }
        val store = Store(context)
        for ((from, body) in bySender) store.add(from, body.toString(), ts)
        store.close()
    }
}
