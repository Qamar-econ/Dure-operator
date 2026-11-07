package org.dure.relay

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.io.File
import java.security.MessageDigest

/** Received SMS waiting for the laptop, kept in the app's private storage. */
class Store(context: Context) : SQLiteOpenHelper(context, "relay.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE inbox (id INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL, " +
                "body TEXT NOT NULL, ts INTEGER NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}

    fun add(sender: String, body: String, ts: Long) {
        val v = ContentValues().apply {
            put("sender", sender.take(20)); put("body", body.take(2000)); put("ts", ts)
        }
        writableDatabase.insert("inbox", null, v)
        // keep at most 30 days of messages on the phone
        writableDatabase.delete("inbox", "ts < ?", arrayOf((System.currentTimeMillis() - 30L * 86400000L).toString()))
    }

    data class Msg(val id: Long, val sender: String, val body: String, val ts: Long)

    fun after(id: Long, limit: Int = 200): List<Msg> {
        val out = ArrayList<Msg>()
        readableDatabase.rawQuery("SELECT id, sender, body, ts FROM inbox WHERE id > ? ORDER BY id LIMIT ?",
            arrayOf(id.toString(), limit.toString())).use { c ->
            while (c.moveToNext()) out.add(Msg(c.getLong(0), c.getString(1), c.getString(2), c.getLong(3)))
        }
        return out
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
