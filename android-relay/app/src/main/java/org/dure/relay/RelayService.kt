package org.dure.relay

import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.telephony.SmsManager
import android.telephony.SubscriptionManager
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * A tiny HTTP server on 127.0.0.1:8765 (never on Wi-Fi). The laptop reaches it through
 * `adb forward` over USB. Every request must carry X-Dure-Token; every response carries it back
 * so the laptop knows it is talking to this app.
 */
class RelayService : Service() {
    private var server: ServerSocket? = null
    private val pool = Executors.newFixedThreadPool(2)
    private val sendSeq = AtomicInteger(0)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForegroundNotice()
        if (server == null) Thread(::serve, "relay-server").start()
        if (!watching) { watching = true; Thread(::watchMms, "relay-mms").start() }
        return START_STICKY
    }

    override fun onDestroy() {
        server?.close(); pool.shutdownNow(); super.onDestroy()
    }

    private fun startForegroundNotice() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("relay", "Dure relay", NotificationManager.IMPORTANCE_LOW))
        val n: Notification = Notification.Builder(this, "relay")
            .setContentTitle("Dure relay running")
            .setContentText("Passing SMS to the Dure laptop over USB")
            .setSmallIcon(android.R.drawable.stat_notify_chat)
            .setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else startForeground(1, n)
    }

    @Volatile private var watching = false

    private fun watchMms() {
        while (server?.isClosed != true) {
            if (checkSelfPermission(android.Manifest.permission.READ_SMS) == android.content.pm.PackageManager.PERMISSION_GRANTED) {
                try { Mms.poll(this) } catch (e: Exception) { /* the message store can be busy; try again */ }
            }
            try { Thread.sleep(5000) } catch (e: InterruptedException) { break }
        }
    }

    private fun serve() {
        val s = ServerSocket(PORT, 8, InetAddress.getByName("127.0.0.1"))
        server = s
        while (!s.isClosed) {
            val c = try { s.accept() } catch (e: Exception) { break }
            if (!c.inetAddress.isLoopbackAddress) { c.close(); continue }
            pool.execute { handle(c) }
        }
    }

    private fun handle(c: Socket) {
        c.use { sock ->
            sock.soTimeout = 15000
            val input = BufferedInputStream(sock.getInputStream())
            val out = sock.getOutputStream()
            val token = Token.load(this)
            try {
                val head = readHead(input) ?: return reply(out, 400, "{}", token)
                val lines = head.split("\r\n")
                val (method, path) = lines[0].split(" ").let { if (it.size >= 2) it[0] to it[1] else return reply(out, 400, "{}", token) }
                val headers = lines.drop(1).mapNotNull { l -> l.indexOf(':').takeIf { it > 0 }?.let { l.substring(0, it).trim().lowercase() to l.substring(it + 1).trim() } }.toMap()
                if (token == null || !Token.matches(token, headers["x-dure-token"])) return reply(out, 401, "{}", null)
                getSharedPreferences("relay", MODE_PRIVATE).edit().putLong("last_laptop", System.currentTimeMillis()).apply()
                val len = headers["content-length"]?.toIntOrNull() ?: 0
                if (len < 0 || len > 8192) return reply(out, 413, "{}", token)
                val body = ByteArray(len).also { var r = 0; while (r < len) { val n = input.read(it, r, len - r); if (n < 0) break; r += n } }
                when {
                    method == "GET" && path == "/health" ->
                        reply(out, 200, JSONObject().put("ok", true).put("battery", battery()).put("version", VERSION)
                            .put("sim", Sim.label(this)).put("photos", checkSelfPermission(android.Manifest.permission.READ_SMS) ==
                                android.content.pm.PackageManager.PERMISSION_GRANTED).toString(), token)
                    method == "GET" && path.startsWith("/inbox") -> {
                        val after = Regex("after=(\\d{1,18})").find(path)?.groupValues?.get(1)?.toLong() ?: 0L
                        val arr = JSONArray()
                        val store = Store(this)
                        for (m in store.after(after)) arr.put(JSONObject().put("id", m.id).put("from", m.sender).put("text", m.body)
                            .put("ts", m.ts).put("kind", m.kind))
                        store.close()
                        reply(out, 200, arr.toString(), token)
                    }
                    method == "GET" && path.startsWith("/photo") -> {
                        val id = Regex("id=(\\d{1,18})").find(path)?.groupValues?.get(1)?.toLong() ?: -1L
                        val store = Store(this)
                        val f = store.photoOf(id)
                        store.close()
                        if (f == null) return reply(out, 404, "{}", token)
                        reply(out, 200, JSONObject().put("id", id).put("data", Base64.encodeToString(f.readBytes(), Base64.NO_WRAP)).toString(), token)
                    }
                    method == "POST" && path == "/send" -> {
                        val j = JSONObject(String(body, Charsets.UTF_8))
                        val to = j.optString("to"); val text = j.optString("text")
                        if (!Regex("^\\+?[0-9]{6,15}$").matches(to) || text.isEmpty() || text.length > 1000)
                            return reply(out, 400, "{\"status\":\"failed\"}", token)
                        reply(out, 200, JSONObject().put("status", if (send(to, text)) "sent" else "failed").toString(), token)
                    }
                    method == "POST" && path == "/call" -> {
                        val to = JSONObject(String(body, Charsets.UTF_8)).optString("to")
                        if (!Regex("^\\+?[0-9]{6,15}$").matches(to)) return reply(out, 400, "{\"status\":\"failed\"}", token)
                        reply(out, 200, JSONObject().put("status", dial(to)).toString(), token)
                    }
                    else -> reply(out, 404, "{}", token)
                }
            } catch (e: Exception) {
                reply(out, 500, "{}", token)
            }
        }
    }

    private fun readHead(input: BufferedInputStream): String? {
        val sb = StringBuilder()
        while (sb.length < 8192) {
            val b = input.read()
            if (b < 0) return null
            sb.append(b.toChar())
            if (sb.endsWith("\r\n\r\n")) return sb.substring(0, sb.length - 4)
        }
        return null
    }

    private fun reply(out: OutputStream, code: Int, json: String, token: String?) {
        val bytes = json.toByteArray(Charsets.UTF_8)
        val head = "HTTP/1.1 $code X\r\nContent-Type: application/json\r\nContent-Length: ${bytes.size}\r\n" +
                (if (token != null && code != 401) "X-Dure-Token: $token\r\n" else "") + "Connection: close\r\n\r\n"
        out.write(head.toByteArray()); out.write(bytes); out.flush()
    }

    /** Sends and waits up to 30 s for the radio's result for every part. */
    private fun send(to: String, text: String): Boolean {
        val ok = sendOnce(to, text)
        Store(this).also { it.count(if (ok) "sms_out" else "sms_failed"); it.close() }
        return ok
    }

    private fun sendOnce(to: String, text: String): Boolean {
        val sms = Sim.manager(this)
        val parts = sms.divideMessage(text)
        val action = "org.dure.relay.SENT.${sendSeq.incrementAndGet()}"
        val latch = CountDownLatch(parts.size)
        var ok = true
        val rx = object : BroadcastReceiver() {
            override fun onReceive(ctx: Context, i: Intent) {
                if (resultCode != Activity.RESULT_OK) ok = false
                latch.countDown()
            }
        }
        val filter = IntentFilter(action)
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(rx, filter, Context.RECEIVER_NOT_EXPORTED) else registerReceiver(rx, filter)
        try {
            val intents = ArrayList((0 until parts.size).map {
                PendingIntent.getBroadcast(this, it, Intent(action).setPackage(packageName), PendingIntent.FLAG_IMMUTABLE)
            })
            sms.sendMultipartTextMessage(to, null, parts, intents, null)
            return latch.await(30, TimeUnit.SECONDS) && ok
        } catch (e: Exception) {
            return false
        } finally {
            unregisterReceiver(rx)
        }
    }

    /**
     * The operator clicked "call" in Dure: this phone rings the number and the operator talks on the phone.
     * With the Phone permission the call is placed through Telecom (allowed from a foreground service). Without it, a
     * notification waits: one tap opens the dialer with the number filled in, because Android only lets an app that
     * is not on screen open another screen when the user taps.
     */
    private fun dial(to: String): String {
        val uri = android.net.Uri.fromParts("tel", to, null)
        if (checkSelfPermission(android.Manifest.permission.CALL_PHONE) == android.content.pm.PackageManager.PERMISSION_GRANTED) {
            try {
                getSystemService(android.telecom.TelecomManager::class.java).placeCall(uri, android.os.Bundle())
                Store(this).also { it.count("calls_out"); it.close() }
                return "dialing"
            } catch (e: SecurityException) { /* fall through to the notification */ }
        }
        val tap = PendingIntent.getActivity(this, 7, Intent(Intent.ACTION_DIAL, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("calls", "Calls from Dure", NotificationManager.IMPORTANCE_HIGH))
        nm.notify(2, Notification.Builder(this, "calls").setContentTitle("Call $to").setContentText("Tap to call from this phone")
            .setSmallIcon(android.R.drawable.sym_action_call).setContentIntent(tap).setAutoCancel(true).build())
        return "tap_phone"
    }

    private fun battery(): Int {
        val bm = getSystemService(android.os.BatteryManager::class.java)
        return bm.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY)
    }

    companion object { const val PORT = 8765; const val VERSION = "3.0.0" }
}
