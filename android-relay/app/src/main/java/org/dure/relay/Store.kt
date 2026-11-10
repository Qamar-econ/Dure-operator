package org.dure.relay

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.io.File
import java.security.MessageDigest

/** Received SMS waiting for the laptop, kept in the app's private storage. */
class Store(private val context: Context) : SQLiteOpenHelper(context, "relay.db", null, 2) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE inbox (id INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL, " +
                "body TEXT NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'sms', photo TEXT)")
        db.execSQL("CREATE TABLE stats (day TEXT NOT NULL, what TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (day, what))")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) {
            db.execSQL("ALTER TABLE inbox ADD COLUMN kind TEXT NOT NULL DEFAULT 'sms'")
            db.execSQL("ALTER TABLE inbox ADD COLUMN photo TEXT")
            db.execSQL("CREATE TABLE IF NOT EXISTS stats (day TEXT NOT NULL, what TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (day, what))")
        }
    }

    fun add(sender: String, body: String, ts: Long, kind: String = "sms", photo: String? = null) {
        val v = ContentValues().apply {
            put("sender", sender.take(20)); put("body", body.take(2000)); put("ts", ts); put("kind", kind); put("photo", photo)
        }
        writableDatabase.insert("inbox", null, v)
        count(if (kind == "photo") "photos_in" else "sms_in")
        // keep at most 30 days of messages (and their photos) on the phone
        val cutoff = (System.currentTimeMillis() - 30L * 86400000L).toString()
        readableDatabase.rawQuery("SELECT photo FROM inbox WHERE ts < ? AND photo IS NOT NULL", arrayOf(cutoff)).use { c ->
            while (c.moveToNext()) File(photoDir(context), c.getString(0)).delete()
        }
        writableDatabase.delete("inbox", "ts < ?", arrayOf(cutoff))
    }

    data class Msg(val id: Long, val sender: String, val body: String, val ts: Long, val kind: String, val photo: String?)

    fun after(id: Long, limit: Int = 200): List<Msg> {
        val out = ArrayList<Msg>()
        readableDatabase.rawQuery("SELECT id, sender, body, ts, kind, photo FROM inbox WHERE id > ? ORDER BY id LIMIT ?",
            arrayOf(id.toString(), limit.toString())).use { c ->
            while (c.moveToNext()) out.add(Msg(c.getLong(0), c.getString(1), c.getString(2), c.getLong(3), c.getString(4), c.getString(5)))
        }
        return out
    }

    fun photoOf(id: Long): File? {
        readableDatabase.rawQuery("SELECT photo FROM inbox WHERE id = ?", arrayOf(id.toString())).use { c ->
            if (c.moveToNext() && !c.isNull(0)) return File(photoDir(context), c.getString(0)).takeIf { it.exists() }
        }
        return null
    }

    fun count(what: String, by: Int = 1) {
        writableDatabase.execSQL("INSERT INTO stats(day, what, n) VALUES(date('now','localtime'), ?, ?) " +
                "ON CONFLICT(day, what) DO UPDATE SET n = n + ?", arrayOf(what, by, by))
    }

    fun today(): Map<String, Int> {
        val out = HashMap<String, Int>()
        readableDatabase.rawQuery("SELECT what, n FROM stats WHERE day = date('now','localtime')", null).use { c ->
            while (c.moveToNext()) out[c.getString(0)] = c.getInt(1)
        }
        return out
    }

    companion object {
        fun photoDir(ctx: Context): File = File(ctx.filesDir, "photos").also { it.mkdirs() }
    }
}

/**
 * The shared secret. The laptop pairs by pushing a one-time file with adb:
 *   adb push token.txt /sdcard/Android/data/org.dure.relay/files/pair.txt
 * The app moves it into private storage and deletes the file.
 */
object Token {
    private const val PREFS = "relay"

    /** Reads the saved secret. Only the visible app screen may adopt a new one (adopt = true). */
    fun load(ctx: Context, adopt: Boolean = false): String? {
        val pair = File(ctx.getExternalFilesDir(null), "pair.txt")
        if (adopt && pair.exists()) {
            val t = pair.readText().trim()
            pair.delete()
            if (t.length >= 40 && t.all { it.isLetterOrDigit() || it == '-' || it == '_' }) {
                ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString("token", t).apply()
            }
        }
        return ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("token", null)
    }

    fun matches(expected: String, given: String?): Boolean {
        if (given == null) return false
        return MessageDigest.isEqual(expected.toByteArray(), given.toByteArray())   // constant time
    }
}
