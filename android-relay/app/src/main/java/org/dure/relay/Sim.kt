package org.dure.relay

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.SmsManager
import android.telephony.SubscriptionManager

/** Which SIM sends Dure's texts, on a dual-SIM phone. Chosen on the app screen; default is the phone's SMS SIM. */
object Sim {
    data class Choice(val id: Int, val label: String)

    fun list(ctx: Context): List<Choice> {
        if (ctx.checkSelfPermission(Manifest.permission.READ_PHONE_STATE) != PackageManager.PERMISSION_GRANTED) return emptyList()
        val sm = ctx.getSystemService(SubscriptionManager::class.java) ?: return emptyList()
        return try {
            sm.activeSubscriptionInfoList.orEmpty().map { Choice(it.subscriptionId, "SIM ${it.simSlotIndex + 1}: ${it.displayName}") }
        } catch (e: SecurityException) { emptyList() }
    }

    fun chosen(ctx: Context): Int = ctx.getSharedPreferences("relay", Context.MODE_PRIVATE).getInt("sim", -1)

    fun choose(ctx: Context, id: Int) = ctx.getSharedPreferences("relay", Context.MODE_PRIVATE).edit().putInt("sim", id).apply()

    fun label(ctx: Context): String = list(ctx).firstOrNull { it.id == chosen(ctx) }?.label ?: "default SIM"

    fun manager(ctx: Context): SmsManager {
        val base = if (Build.VERSION.SDK_INT >= 31) ctx.getSystemService(SmsManager::class.java) else @Suppress("DEPRECATION") SmsManager.getDefault()
        val id = chosen(ctx)
        if (id < 0) return base
        return if (Build.VERSION.SDK_INT >= 31) base.createForSubscriptionId(id) else @Suppress("DEPRECATION") SmsManager.getSmsManagerForSubscriptionId(id)
    }
}
