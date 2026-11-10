package org.dure.relay

import android.content.Context
import android.net.Uri
import java.io.File
import java.util.UUID

/**
 * Picks up photos farmers send by MMS. Dure Relay is not the phone's default messaging app, so it reads
 * new MMS from the system's message store (READ_SMS) every few seconds instead of receiving them directly.
 * Only images up to 8 MB are kept; the photo goes to the laptop with the sender's number and any caption.
 */
object Mms {
    private const val MAX = 8 * 1024 * 1024
    private const val KEY = "mms_last_id"

    fun poll(ctx: Context) {
        val prefs = ctx.getSharedPreferences("relay", Context.MODE_PRIVATE)
        var last = prefs.getLong(KEY, -1L)
        val cr = ctx.contentResolver
        if (last < 0) {          // first run: start from now, never forward old photos
            cr.query(Uri.parse("content://mms/inbox"), arrayOf("_id"), null, null, "_id DESC")?.use { c ->
                last = if (c.moveToFirst()) c.getLong(0) else 0L
            }
            prefs.edit().putLong(KEY, maxOf(last, 0L)).apply()
            return
        }
        val ids = ArrayList<Pair<Long, Long>>()
        cr.query(Uri.parse("content://mms/inbox"), arrayOf("_id", "date"), "_id > ?", arrayOf(last.toString()), "_id ASC")?.use { c ->
            while (c.moveToNext()) ids.add(c.getLong(0) to c.getLong(1) * 1000L)
        }
        val store = Store(ctx)
        try {
            for ((id, ts) in ids) {
                val from = sender(ctx, id)
                var caption = ""
                var saved: String? = null
                cr.query(Uri.parse("content://mms/part"), arrayOf("_id", "ct", "text"), "mid = ?", arrayOf(id.toString()), null)?.use { p ->
                    while (p.moveToNext()) {
                        val ct = p.getString(1) ?: ""
                        if (ct == "text/plain") caption += (p.getString(2) ?: "")
                        else if (saved == null && (ct == "image/jpeg" || ct == "image/jpg" || ct == "image/png" || ct == "image/webp")) {
                            val name = UUID.randomUUID().toString() + ".img"
                            val f = File(Store.photoDir(ctx), name)
                            var n = 0
                            cr.openInputStream(Uri.parse("content://mms/part/" + p.getLong(0)))?.use { inp ->
                                f.outputStream().use { out ->
                                    val buf = ByteArray(65536)
                                    while (true) { val r = inp.read(buf); if (r < 0) break; n += r; if (n > MAX) break; out.write(buf, 0, r) }
                                }
                            }
                            if (n in 1..MAX) saved = name else f.delete()
                        }
                    }
                }
                if (from != null && (saved != null || caption.isNotBlank())) {
                    store.add(from, caption.take(1000), ts, if (saved != null) "photo" else "sms", saved)
                }
                prefs.edit().putLong(KEY, id).apply()
            }
        } finally { store.close() }
    }

    private fun sender(ctx: Context, id: Long): String? {
        ctx.contentResolver.query(Uri.parse("content://mms/$id/addr"), arrayOf("address", "type"), "type = 137", null, null)?.use { c ->
            if (c.moveToFirst()) return c.getString(0)?.filter { it == '+' || it.isDigit() }?.takeIf { it.length in 6..16 }
        }
        return null
    }
}
