package org.dure.testphone

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.text.InputType
import android.util.Base64
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.Executors

/**
 * Dure Test Phone: a messages app for practising with Dure's simulation. It looks and works like the phone's
 * own Messages app, but it has no SIM, sends no SMS and uses no internet. Pick a virtual farmer, buyer or driver,
 * and text Dure as them over the USB cable.
 */
class MainActivity : Activity() {
    private lateinit var api: Api
    private val io = Executors.newSingleThreadExecutor()
    private val ui = Handler(Looper.getMainLooper())
    private var poll: Runnable? = null
    private var screen = "pair"
    private var me: JSONObject? = null          // the person this phone is playing
    private var shown = -1                       // id of the newest message on screen
    private var chatList: LinearLayout? = null
    private var chatScroll: ScrollView? = null
    private var listSnippet: TextView? = null
    private var listTime: TextView? = null
    private var statusLine: TextView? = null

    // One UI-like colours
    private val BG = Color.parseColor("#FCFCFC")
    private val INK = Color.parseColor("#111111")
    private val GREY = Color.parseColor("#7C7C7C")
    private val LINE = Color.parseColor("#E6E6E6")
    private val THEIRS = Color.parseColor("#EFEFF1")
    private val MINE = Color.parseColor("#D3E3FD")
    private val MINE_INK = Color.parseColor("#041E49")
    private val BLUE = Color.parseColor("#3E7BFA")
    private val AVATAR = mapOf("farmer" to "#4E8B5C", "buyer" to "#C98A2B", "driver" to "#2B4A80", "dure" to "#1D3461")

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        api = Api(this)
        window.statusBarColor = BG
        window.navigationBarColor = BG
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
    }

    override fun onResume() {
        super.onResume()
        if (api.takePairingFile()) me = null
        if (!api.paired) showPair("") else if (me == null) showPeople() else showList()
    }

    override fun onPause() {
        super.onPause()
        stopPolling()
    }

    @Deprecated("Activity back handling without AndroidX")
    override fun onBackPressed() {
        when (screen) {
            "chat" -> showList()
            "list" -> showPeople()
            else -> @Suppress("DEPRECATION") super.onBackPressed()
        }
    }

    // ------------------------------------------------------------------ helpers
    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    private fun text(s: String, size: Float, color: Int = INK, bold: Boolean = false) = TextView(this).apply {
        text = s
        setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
        setTextColor(color)
        if (bold) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }

    private fun round(color: Int, r: Int) = GradientDrawable().apply { setColor(color); cornerRadius = dp(r).toFloat() }

    private fun avatar(name: String, role: String, size: Int = 46) = TextView(this).apply {
        text = name.trim().take(1).uppercase(Locale.ROOT)
        gravity = Gravity.CENTER
        setTextColor(Color.WHITE)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, size / 2.6f)
        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Color.parseColor(AVATAR[role] ?: "#888888")) }
        layoutParams = LinearLayout.LayoutParams(dp(size), dp(size))
    }

    private fun root(): LinearLayout {
        val l = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(BG) }
        l.setOnApplyWindowInsetsListener { v, ins ->
            if (Build.VERSION.SDK_INT >= 30) {
                val bars = ins.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                v.setPadding(0, bars.top, 0, bars.bottom)
            } else {
                // Android 8 to 10 (e.g. Galaxy Note 9): the older inset fields
                @Suppress("DEPRECATION") v.setPadding(0, ins.systemWindowInsetTop, 0, ins.systemWindowInsetBottom)
            }
            ins
        }
        setContentView(l)
        return l
    }

    /** One UI's large title: lots of air above, so the thumb reaches the content. */
    private fun bigTitle(parent: LinearLayout, title: String, sub: String?) {
        val h = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            minimumHeight = (resources.displayMetrics.heightPixels * 0.24).toInt()
            setPadding(dp(24), dp(24), dp(24), dp(16))
        }
        h.addView(text(title, 30f).apply { gravity = Gravity.CENTER })
        if (sub != null) h.addView(text(sub, 14f, GREY).apply { gravity = Gravity.CENTER; setPadding(0, dp(8), 0, 0) })
        parent.addView(h)
    }

    private fun background(work: () -> Unit) = io.execute {
        try {
            work()
        } catch (e: Api.Problem) {
            ui.post { problem(e.code, e.message ?: "") }
        } catch (e: Exception) {
            ui.post { problem(0, "") }
        }
    }

    private fun problem(code: Int, msg: String) {
        when (code) {
            401 -> { api.forget(); showPair("This phone is no longer paired. Pair it again from Dure.") }
            404 -> if (msg.contains("simulation")) showPair("Dure is in Live mode. The test phone works only in Simulation.")
                   else statusLine?.text = msg
            0 -> statusLine?.text = "Can't reach Dure. Check the USB cable and that Dure is open in Simulation."
            else -> statusLine?.text = msg
        }
    }

    private fun stopPolling() { poll?.let { ui.removeCallbacks(it) }; poll = null }

    private fun every(ms: Long, work: () -> Unit) {
        stopPolling()
        val r = object : Runnable { override fun run() { work(); ui.postDelayed(this, ms) } }
        poll = r
        ui.post(r)
    }

    // ------------------------------------------------------------------ screen 1: pairing
    private fun showPair(note: String) {
        screen = "pair"; stopPolling()
        val r = root()
        bigTitle(r, "Dure Test Phone", "Text Dure's simulation as a farmer, buyer or driver. No SIM, no internet: only the USB cable.")
        val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(24), dp(8), dp(24), dp(24)) }
        val steps = listOf(
            "Open Dure on the laptop in Simulation.",
            "Connect this phone with a USB cable and allow USB debugging.",
            "In Dure, open Settings and press Connect test phone.")
        steps.forEachIndexed { i, s ->
            body.addView(LinearLayout(this).apply {
                setPadding(0, dp(10), 0, dp(10))
                addView(text("${i + 1}", 16f, BLUE, true).apply { minWidth = dp(28) })
                addView(text(s, 16f))
            })
        }
        if (note.isNotEmpty()) body.addView(text(note, 14f, Color.parseColor("#A8452A")).apply { setPadding(0, dp(16), 0, 0) })
        body.addView(Button(this).apply {
            text = "Check again"
            isAllCaps = false
            setTextColor(Color.WHITE)
            background = round(BLUE, 24)
            setOnClickListener { onResume() }
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(52)).apply { topMargin = dp(28) }
        })
        r.addView(body)
    }

    // ------------------------------------------------------------------ screen 2: who are you?
    private fun showPeople() {
        screen = "people"; stopPolling()
        val r = root()
        bigTitle(r, "Who are you?", "This phone becomes their phone. The simulation stops answering for them.")
        statusLine = text("Loading…", 14f, GREY).apply { setPadding(dp(24), 0, dp(24), dp(8)) }
        r.addView(statusLine)
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(12), 0, dp(12), dp(24)) }
        r.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        background {
            val people = api.people()
            ui.post {
                statusLine?.text = ""
                for ((role, title) in listOf("farmer" to "Farmers", "buyer" to "Buyers", "driver" to "Truck drivers")) {
                    val group = (0 until people.length()).map { people.getJSONObject(it) }.filter { it.getString("role") == role }
                    if (group.isEmpty()) continue
                    list.addView(text(title, 14f, GREY, true).apply { setPadding(dp(12), dp(18), 0, dp(6)) })
                    val card = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; background = round(Color.WHITE, 22) }
                    group.forEachIndexed { i, p ->
                        if (i > 0) card.addView(View(this).apply { setBackgroundColor(LINE) }, LinearLayout.LayoutParams(-1, 1).apply { leftMargin = dp(74) })
                        card.addView(personRow(p))
                    }
                    list.addView(card)
                }
            }
        }
    }

    private fun personRow(p: JSONObject) = LinearLayout(this).apply {
        gravity = Gravity.CENTER_VERTICAL
        setPadding(dp(14), dp(12), dp(14), dp(12))
        minimumHeight = dp(64)
        addView(avatar(p.getString("name"), p.getString("role")))
        addView(LinearLayout(this@MainActivity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), 0, 0, 0)
            addView(text(p.getString("name"), 17f))
            val where = p.optString("village", "").takeIf { it.isNotEmpty() && it != "null" }
            addView(text(listOfNotNull(where, p.getString("phone")).joinToString("   "), 13f, GREY))
        })
        isClickable = true
        setOnClickListener {
            background { api.hold(p.getInt("id")); ui.post { me = p; shown = -1; showList() } }
        }
    }

    // ------------------------------------------------------------------ screen 3: messages list
    private fun showList() {
        screen = "list"
        val p = me ?: return showPeople()
        val r = root()
        val top = LinearLayout(this).apply { gravity = Gravity.END; setPadding(dp(8), dp(4), dp(8), 0) }
        top.addView(Button(this).apply {
            text = "Switch person"; isAllCaps = false; setTextColor(BLUE); setBackgroundColor(Color.TRANSPARENT)
            setOnClickListener { me = null; showPeople() }
        })
        r.addView(top)
        bigTitle(r, "Messages", "You are ${p.getString("name")}, ${p.getString("role")}")
        val card = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(14))
            background = round(Color.WHITE, 22)
        }
        card.addView(avatar("D", "dure", 50))
        val mid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(14), 0, dp(8), 0) }
        mid.addView(text("Dure", 17f, INK, true))
        listSnippet = text("", 14f, GREY).apply { maxLines = 2 }
        mid.addView(listSnippet)
        card.addView(mid, LinearLayout.LayoutParams(0, -2, 1f))
        listTime = text("", 12f, GREY)
        card.addView(listTime)
        card.isClickable = true
        card.setOnClickListener { showChat() }
        r.addView(card, LinearLayout.LayoutParams(-1, -2).apply { setMargins(dp(12), 0, dp(12), 0) })
        statusLine = text("", 13f, GREY).apply { setPadding(dp(24), dp(14), dp(24), 0) }
        r.addView(statusLine)
        every(4000) {
            background {
                val t = api.thread(p.getInt("id"))
                val msgs = t.getJSONArray("messages")
                ui.post {
                    statusLine?.text = ""
                    if (msgs.length() == 0) { listSnippet?.text = "No messages yet. Tap to text Dure."; listTime?.text = "" }
                    else {
                        val last = msgs.getJSONObject(msgs.length() - 1)
                        listSnippet?.text = last.getString("text")
                        listTime?.text = clock(last.optString("created_at"))
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------ screen 4: the conversation
    private fun showChat() {
        screen = "chat"
        val p = me ?: return showPeople()
        shown = -1
        val r = root()
        val bar = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(dp(4), dp(6), dp(16), dp(6)) }
        bar.addView(Button(this).apply {
            text = "‹"; setTextSize(TypedValue.COMPLEX_UNIT_SP, 30f); setTextColor(INK); setBackgroundColor(Color.TRANSPARENT)
            contentDescription = "Back"
            setOnClickListener { showList() }
        }, LinearLayout.LayoutParams(dp(52), dp(52)))
        val who = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        who.addView(text("Dure", 19f, INK, true))
        who.addView(text(if (p.getString("role") == "farmer") "Selling line" else "Buying line", 12f, GREY))
        bar.addView(who)
        r.addView(bar)
        statusLine = text("", 13f, Color.parseColor("#A8452A")).apply { setPadding(dp(20), 0, dp(20), 0) }
        r.addView(statusLine)

        chatList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(12), dp(8), dp(12), dp(12)) }
        chatScroll = ScrollView(this).apply { addView(chatList); isFillViewport = true }
        r.addView(chatScroll, LinearLayout.LayoutParams(-1, 0, 1f))

        // input bar: attach, text field, send
        val input = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(dp(8), dp(6), dp(8), dp(10)) }
        if (p.getString("role") == "farmer") {
            input.addView(Button(this).apply {
                text = "+"; setTextSize(TypedValue.COMPLEX_UNIT_SP, 24f); setTextColor(INK)
                background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(THEIRS) }
                contentDescription = "Attach a photo of the coffee"
                setOnClickListener { pickPhoto() }
            }, LinearLayout.LayoutParams(dp(44), dp(44)).apply { rightMargin = dp(6) })
        }
        val field = EditText(this).apply {
            hint = "Enter message"
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
            background = round(THEIRS, 24)
            setPadding(dp(18), dp(10), dp(18), dp(10))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            maxLines = 5
            imeOptions = EditorInfo.IME_ACTION_SEND
            filters = arrayOf(android.text.InputFilter.LengthFilter(480))
        }
        input.addView(field, LinearLayout.LayoutParams(0, -2, 1f))
        val send = Button(this).apply {
            text = "➤"; setTextSize(TypedValue.COMPLEX_UNIT_SP, 18f); setTextColor(Color.WHITE)
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(BLUE) }
            contentDescription = "Send"
        }
        input.addView(send, LinearLayout.LayoutParams(dp(44), dp(44)).apply { leftMargin = dp(6) })
        r.addView(input)

        send.setOnClickListener {
            val msg = field.text.toString().trim()
            if (msg.isEmpty()) return@setOnClickListener
            field.setText("")
            bubble(msg, true, "Sending…", pending = true)
            background { api.send(p.getInt("id"), msg); refresh(p) }
        }
        every(2000) { background { refresh(p) } }
    }

    private fun refresh(p: JSONObject) {
        val msgs = api.thread(p.getInt("id")).getJSONArray("messages")
        ui.post { if (screen == "chat") draw(msgs) }
    }

    private fun draw(msgs: JSONArray) {
        val list = chatList ?: return
        val newest = if (msgs.length() > 0) msgs.getJSONObject(msgs.length() - 1).getInt("id") else 0
        if (newest == shown && list.childCount > 0 && list.findViewWithTag<View>("pending") == null) return
        shown = newest
        statusLine?.text = ""
        list.removeAllViews()
        var day = ""
        for (i in 0 until msgs.length()) {
            val m = msgs.getJSONObject(i)
            val at = m.optString("created_at")
            val d = at.take(10)
            if (d != day && d.length == 10) {
                day = d
                list.addView(text(longDate(d), 12f, GREY).apply {
                    gravity = Gravity.CENTER; setPadding(0, dp(14), 0, dp(8))
                }, LinearLayout.LayoutParams(-1, -2))
            }
            bubble(m.getString("text"), m.getString("direction") == "in", clock(at))
        }
        if (msgs.length() == 0) list.addView(text("Text Dure as you would by SMS, in English.\nFor example: coffee 120kg grade B 2.80",
            14f, GREY).apply { gravity = Gravity.CENTER; setPadding(dp(24), dp(40), dp(24), 0) }, LinearLayout.LayoutParams(-1, -2))
        chatScroll?.post { chatScroll?.fullScroll(View.FOCUS_DOWN) }
    }

    /** mine = sent from this phone (right, blue); otherwise Dure's text (left, grey). */
    private fun bubble(msg: String, mine: Boolean, time: String, pending: Boolean = false) {
        val list = chatList ?: return
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = if (mine) Gravity.END else Gravity.START
            setPadding(0, dp(3), 0, dp(3))
            if (pending) tag = "pending"
        }
        val b = text(msg, 16f, if (mine) MINE_INK else INK).apply {
            background = round(if (mine) MINE else THEIRS, 20)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            maxWidth = (resources.displayMetrics.widthPixels * 0.76).toInt()
            setTextIsSelectable(true)
        }
        row.addView(b, LinearLayout.LayoutParams(-2, -2))
        row.addView(text(time, 11f, GREY).apply { setPadding(dp(6), dp(2), dp(6), 0) })
        list.addView(row, LinearLayout.LayoutParams(-1, -2))
        chatScroll?.post { chatScroll?.fullScroll(View.FOCUS_DOWN) }
    }

    private fun clock(at: String) = if (at.length >= 16) at.substring(11, 16) else ""

    private fun longDate(d: String) = try {
        LocalDate.parse(d).format(DateTimeFormatter.ofPattern("EEEE, d MMMM yyyy", Locale.ENGLISH))
    } catch (e: Exception) { d }

    // ------------------------------------------------------------------ photos (farmers)
    private fun pickPhoto() {
        val i = if (Build.VERSION.SDK_INT >= 33) Intent(MediaStore.ACTION_PICK_IMAGES)
                else Intent(Intent.ACTION_GET_CONTENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE)
        @Suppress("DEPRECATION") startActivityForResult(i, 7)
    }

    @Deprecated("Activity result without AndroidX")
    override fun onActivityResult(req: Int, res: Int, data: Intent?) {
        @Suppress("DEPRECATION") super.onActivityResult(req, res, data)
        val uri: Uri = data?.data ?: return
        val p = me ?: return
        if (req != 7 || res != RESULT_OK) return
        bubble("Photo", true, "Sending…", pending = true)
        background {
            val jpeg = shrink(uri) ?: throw Api.Problem(400, "That file is not a photo.")
            api.photo(p.getInt("id"), Base64.encodeToString(jpeg, Base64.NO_WRAP))
            refresh(p)
        }
    }

    /** Longest side 1600 px, JPEG: what an MMS would carry, and well under Dure's size limit. */
    private fun shrink(uri: Uri): ByteArray? {
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, o) }
        if (o.outWidth <= 0 || o.outHeight <= 0) return null
        var s = 1
        while (maxOf(o.outWidth, o.outHeight) / (s * 2) >= 1600) s *= 2
        val bmp = contentResolver.openInputStream(uri)?.use {
            BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = s })
        } ?: return null
        val k = 1600.0 / maxOf(bmp.width, bmp.height)
        val out = if (k < 1) Bitmap.createScaledBitmap(bmp, (bmp.width * k).toInt(), (bmp.height * k).toInt(), true) else bmp
        return ByteArrayOutputStream().also { out.compress(Bitmap.CompressFormat.JPEG, 85, it) }.toByteArray()
    }

    override fun onDestroy() {
        super.onDestroy()
        io.shutdownNow()
    }
}
