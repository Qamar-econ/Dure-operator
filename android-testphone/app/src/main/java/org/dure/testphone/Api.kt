package org.dure.testphone

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/** Talks to Dure on the laptop. Only 127.0.0.1 is ever contacted; `adb reverse` carries it over the USB cable. */
class Api(private val ctx: Context) {
    class Problem(val code: Int, msg: String) : Exception(msg)

    private val prefs = ctx.getSharedPreferences("pair", Context.MODE_PRIVATE)
    val paired: Boolean get() = token.isNotEmpty()
    private val token: String get() = prefs.getString("token", "") ?: ""
    private val port: Int get() = prefs.getInt("port", 0)

    /** Pairing: the laptop pushes {"token","port"} into this app's own files folder (only adb or this app can
     *  write there). Read it once, check it, keep it in private storage and delete the file. */
    fun takePairingFile(): Boolean {
        val f = File(ctx.getExternalFilesDir(null), "pair.txt")
        if (!f.isFile) return false
        return try {
            val j = JSONObject(f.readText().take(400))
            val t = j.getString("token")
            val p = j.getInt("port")
            if (!Regex("^[A-Za-z0-9_-]{40,64}$").matches(t) || p !in 1024..65535) return false
            prefs.edit().putString("token", t).putInt("port", p).apply()
            true
        } catch (e: Exception) {
            false
        } finally {
            f.delete()
        }
    }

    fun forget() = prefs.edit().clear().apply()

    private fun call(method: String, path: String, body: JSONObject? = null, timeout: Int = 8000): String {
        val c = URL("http", "127.0.0.1", port, path).openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 3000
            c.readTimeout = timeout
            c.instanceFollowRedirects = false
            c.setRequestProperty("x-dure-token", token)
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("content-type", "application/json")
                c.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = c.responseCode
            val stream = if (code in 200..299) c.inputStream else c.errorStream
            val text = stream?.bufferedReader()?.use { it.readText().take(2_000_000) } ?: ""
            if (code !in 200..299) {
                val detail = try { JSONObject(text).optString("detail", "") } catch (e: Exception) { "" }
                throw Problem(code, detail.ifEmpty { "Dure answered $code" })
            }
            return text
        } finally {
            c.disconnect()
        }
    }

    fun people(): JSONArray = JSONArray(call("GET", "/api/testphone/people"))
    fun hold(pid: Int) { call("POST", "/api/testphone/hold", JSONObject().put("pid", pid)) }
    fun thread(pid: Int): JSONObject = JSONObject(call("GET", "/api/testphone/thread?pid=$pid"))
    fun send(pid: Int, text: String) { call("POST", "/api/testphone/send", JSONObject().put("pid", pid).put("text", text), 60000) }
    fun photo(pid: Int, b64: String) { call("POST", "/api/testphone/photo", JSONObject().put("pid", pid).put("data", b64), 60000) }
}
