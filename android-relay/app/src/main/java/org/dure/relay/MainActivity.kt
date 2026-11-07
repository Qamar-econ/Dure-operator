package org.dure.relay

import android.Manifest
import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.widget.LinearLayout
import android.widget.TextView

/** One screen: asks for SMS permissions, battery exemption, and shows whether it is paired. */
@android.annotation.SuppressLint("SetTextI18n", "BatteryLife")   // English-only pilot; sideloaded app
class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val perms = mutableListOf(Manifest.permission.RECEIVE_SMS, Manifest.permission.SEND_SMS)
        if (Build.VERSION.SDK_INT >= 33) perms += Manifest.permission.POST_NOTIFICATIONS
        val missing = perms.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) requestPermissions(missing.toTypedArray(), 1)
        val pm = getSystemService(PowerManager::class.java)
        if (!pm.isIgnoringBatteryOptimizations(packageName)) {
            startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
        }
        startForegroundService(Intent(this, RelayService::class.java))
        val paired = Token.load(this, adopt = true) != null
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(48, 96, 48, 48)
            addView(TextView(context).apply { textSize = 22f; text = "Dure Relay" })
            addView(TextView(context).apply {
                textSize = 16f
                text = (if (paired) "Paired with the Dure laptop.\n" else "Not paired yet. Pair from the Dure laptop.\n") +
                        "Keep this phone plugged in and charging. Do not uninstall or force-stop this app."
            })
        })
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            context.startForegroundService(Intent(context, RelayService::class.java))
        }
    }
}
