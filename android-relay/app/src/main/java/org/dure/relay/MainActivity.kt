package org.dure.relay

import android.Manifest
import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** The relay's only screen: permissions, pairing, which SIM sends, and a live status board. */
@android.annotation.SuppressLint("SetTextI18n", "BatteryLife")   // English-only pilot; sideloaded app
class MainActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())
    private lateinit var status: LinearLayout
    private lateinit var sims: LinearLayout
    private val ink = Color.parseColor("#1D3461")
    private val paper = Color.parseColor("#F4F6FA")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val perms = mutableListOf(Manifest.permission.RECEIVE_SMS, Manifest.permission.SEND_SMS, Manifest.permission.READ_SMS,
            Manifest.permission.READ_PHONE_STATE, Manifest.permission.CALL_PHONE)
        if (Build.VERSION.SDK_INT >= 33) perms += Manifest.permission.POST_NOTIFICATIONS
        val missing = perms.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) requestPermissions(missing.toTypedArray(), 1)
        val pm = getSystemService(PowerManager::class.java)
        if (!pm.isIgnoringBatteryOptimizations(packageName)) {
            startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
        }
        startForegroundService(Intent(this, RelayService::class.java))
        Token.load(this, adopt = true)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(22), dp(36), dp(22), dp(22)); setBackgroundColor(paper) }
        root.addView(TextView(this).apply { text = "Dure Relay"; textSize = 28f; typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL); setTextColor(ink) })
        root.addView(TextView(this).apply { text = "Passes SMS and photos between this phone's SIM and the Dure laptop, over the USB cable only."
            textSize = 15f; setTextColor(Color.parseColor("#4A5873")); setPadding(0, dp(4), 0, dp(14)) })
        status = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(status)
        root.addView(TextView(this).apply { text = "Which SIM sends Dure's texts"; textSize = 17f; setTypeface(null, Typeface.BOLD); setTextColor(ink); setPadding(0, dp(18), 0, dp(6)) })
        sims = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(sims)
        root.addView(TextView(this).apply { textSize = 14f; setTextColor(Color.parseColor("#66728A")); setPadding(0, dp(18), 0, 0)
            text = "Keep this phone plugged in and charging. Do not uninstall or force-stop this app. " +
                "To pair: on the laptop, open \"Pair sell phone\" or \"Pair buy phone\" from the Start menu." })
        setContentView(ScrollView(this).apply { addView(root) })
        drawSims()
        tick()
    }

    override fun onDestroy() { ui.removeCallbacksAndMessages(null); super.onDestroy() }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) { drawSims() }

    private fun tick() {
        val st = Store(this); val t = st.today(); st.close()
        val prefs = getSharedPreferences("relay", MODE_PRIVATE)
        val last = prefs.getLong("last_laptop", 0L)
        val fresh = last > 0 && System.currentTimeMillis() - last < 120_000
        val paired = Token.load(this) != null
        status.removeAllViews()
        status.addView(row(if (!paired) "Not paired yet" else if (fresh) "Connected to the Dure laptop" else "Paired, waiting for the laptop",
            if (!paired) "#A8452A" else if (fresh) "#4E8B5C" else "#C98A2B",
            if (last > 0) "last contact " + SimpleDateFormat("HH:mm:ss", Locale.US).format(Date(last)) else "no contact yet"))
        status.addView(row("Today", "#2B4A80", "${t["sms_in"] ?: 0} received, ${t["photos_in"] ?: 0} photos, ${t["sms_out"] ?: 0} sent" +
            ((t["sms_failed"] ?: 0).let { if (it > 0) ", $it failed" else "" })))
        val photosOk = checkSelfPermission(Manifest.permission.READ_SMS) == PackageManager.PERMISSION_GRANTED
        status.addView(row(if (photosOk) "Photos (MMS) are passed on" else "Photos are not passed on", if (photosOk) "#4E8B5C" else "#C98A2B",
            if (photosOk) "farmers can send a photo of their beans" else "allow 'SMS' permission for this app"))
        val callsOk = checkSelfPermission(Manifest.permission.CALL_PHONE) == PackageManager.PERMISSION_GRANTED
        status.addView(row(if (callsOk) "Calls from the laptop are on" else "Calls from the laptop need a tap",
            if (callsOk) "#4E8B5C" else "#C98A2B",
            if (callsOk) "the phone button in Dure rings people from this phone" else "allow 'Phone' permission; until then the call waits as a notification to tap"))
        ui.postDelayed({ tick() }, 2000)
    }

    private fun drawSims() {
        sims.removeAllViews()
        val list = Sim.list(this)
        if (list.isEmpty()) { sims.addView(TextView(this).apply { text = "Using the phone's default SMS SIM."; textSize = 15f; setTextColor(ink) }); return }
        val chosen = Sim.chosen(this)
        for (c in listOf(Sim.Choice(-1, "Phone's default SMS SIM")) + list) {
            sims.addView(Button(this).apply {
                text = (if (c.id == chosen) "✓ " else "") + c.label; isAllCaps = false; gravity = Gravity.START or Gravity.CENTER_VERTICAL
                setTextColor(if (c.id == chosen) Color.WHITE else ink)
                background = GradientDrawable().apply { cornerRadius = dp(10).toFloat(); setColor(if (c.id == chosen) ink else Color.WHITE); setStroke(dp(1), Color.parseColor("#DCE2EC")) }
                setOnClickListener { Sim.choose(this@MainActivity, c.id); drawSims() }
            }, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(6) })
        }
    }

    private fun row(title: String, color: String, sub: String) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL; setPadding(dp(14), dp(12), dp(14), dp(12)); gravity = Gravity.CENTER_VERTICAL
        background = GradientDrawable().apply { cornerRadius = dp(12).toFloat(); setColor(Color.WHITE); setStroke(dp(1), Color.parseColor("#DCE2EC")) }
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) }
        addView(TextView(context).apply { text = "●"; textSize = 18f; setTextColor(Color.parseColor(color)); setPadding(0, 0, dp(12), 0) })
        addView(LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            addView(TextView(context).apply { text = title; textSize = 16f; setTypeface(null, Typeface.BOLD); setTextColor(ink) })
            addView(TextView(context).apply { text = sub; textSize = 13.5f; setTextColor(Color.parseColor("#66728A")) })
        })
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            context.startForegroundService(Intent(context, RelayService::class.java))
        }
    }
}
