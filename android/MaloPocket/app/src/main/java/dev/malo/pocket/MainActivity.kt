package dev.malo.pocket

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject

class MainActivity : Activity() {

    private lateinit var client: MaloClient
    private val handler = Handler(Looper.getMainLooper())
    @Volatile private var polling = false
    private var linked = false
    private var lastSeq = -1
    private var lastMsgIdx = 0

    private lateinit var tvDot: TextView
    private lateinit var tvStatus: TextView
    private lateinit var tvQueue: TextView
    private lateinit var btnLink: Button
    private lateinit var tvBundle: TextView
    private lateinit var btnCarry: Button
    private lateinit var btnDeliver: Button
    private lateinit var etHost: EditText
    private lateinit var etToken: EditText
    private lateinit var btnConnect: Button
    private lateinit var paneSettings: LinearLayout
    private lateinit var btnCog: Button
    private lateinit var ivAvatarBig: ImageView
    private lateinit var tvBrain: TextView
    private lateinit var btnHeadpat: Button
    private lateinit var paneChat: LinearLayout
    private lateinit var chatScroll: ScrollView
    private lateinit var chatLog: LinearLayout
    private lateinit var etMsg: EditText
    private lateinit var btnSend: Button
    private lateinit var paneTasks: LinearLayout
    private lateinit var tasksList: LinearLayout
    private lateinit var etTaskTitle: EditText
    private lateinit var etTaskDetail: EditText
    private lateinit var btnNewTask: Button
    private lateinit var paneHome: LinearLayout
    private lateinit var tvHealth: TextView
    private lateinit var btnShot: Button
    private lateinit var ivShot: ImageView
    private lateinit var tvState: TextView
    private lateinit var btnChat: Button
    private lateinit var btnTasks: Button
    private lateinit var btnHome: Button
    private lateinit var btnModeLinked: Button
    private lateinit var btnModeLocal: Button
    private lateinit var tvModel: TextView
    private lateinit var btnDownload: Button

    private val local = LocalModel()
    private val store by lazy { ModelStore(this) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // --- crash forensics without adb -------------------------------------
        // boot.txt = breadcrumb of how far the LAST run got (survives SIGKILL /
        // native SIGSEGV, which no Java handler can catch). crash.txt = stack of
        // the last uncaught Java exception. Both replayed into chat on next start.
        val dbg = java.io.File(filesDir, "dbg"); java.io.File(dbg.path).mkdirs()
        val prevBoot = runCatching { java.io.File(dbg, "boot.txt").readText() }.getOrNull()
        val prevCrash = runCatching { java.io.File(dbg, "crash.txt").readText() }.getOrNull()
        runCatching { java.io.File(dbg, "boot.txt").writeText("process start") }
        val defUE = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching { java.io.File(dbg, "crash.txt")
                .writeText("${System.currentTimeMillis()} ${t.name}\n${android.util.Log.getStackTraceString(e)}") }
            defUE?.uncaughtException(t, e)
        }
        // ----------------------------------------------------------------------
        setContentView(R.layout.activity_main)
        client = MaloClient(this)
        lastMsgIdx = getSharedPreferences("malo", MODE_PRIVATE).getInt("lastmsg", 0)

        tvDot = findViewById(R.id.tvDot); tvStatus = findViewById(R.id.tvStatus)
        tvQueue = findViewById(R.id.tvQueue); btnLink = findViewById(R.id.btnLink)
        etHost = findViewById(R.id.etHost); etToken = findViewById(R.id.etToken)
        btnConnect = findViewById(R.id.btnConnect)
        paneChat = findViewById(R.id.paneChat); chatScroll = findViewById(R.id.chatScroll)
        chatLog = findViewById(R.id.chatLog); etMsg = findViewById(R.id.etMsg)
        btnSend = findViewById(R.id.btnSend)
        paneTasks = findViewById(R.id.paneTasks); tasksList = findViewById(R.id.tasksList)
        etTaskTitle = findViewById(R.id.etTaskTitle); etTaskDetail = findViewById(R.id.etTaskDetail)
        btnNewTask = findViewById(R.id.btnNewTask)
        paneHome = findViewById(R.id.paneHome); tvHealth = findViewById(R.id.tvHealth)
        btnShot = findViewById(R.id.btnShot); ivShot = findViewById(R.id.ivShot)
        tvState = findViewById(R.id.tvState)
        paneSettings = findViewById(R.id.paneSettings)
        btnCog = findViewById(R.id.btnCog)
        ivAvatarBig = findViewById(R.id.ivAvatarBig); tvBrain = findViewById(R.id.tvBrain)
        btnHeadpat = findViewById(R.id.btnHeadpat)
        tvBundle = findViewById(R.id.tvBundle); btnCarry = findViewById(R.id.btnCarry)
        btnDeliver = findViewById(R.id.btnDeliver)
        btnChat = findViewById(R.id.btnChat); btnTasks = findViewById(R.id.btnTasks)
        btnHome = findViewById(R.id.btnHome)
        btnModeLinked = findViewById(R.id.btnModeLinked); btnModeLocal = findViewById(R.id.btnModeLocal)
        tvModel = findViewById(R.id.tvModel); btnDownload = findViewById(R.id.btnDownload)

        etHost.setText(client.host)
        etToken.setText(client.token)

        btnConnect.setOnClickListener { connect() }
        btnSend.setOnClickListener { sendMsg() }
        btnNewTask.setOnClickListener { queueTask() }
        btnShot.setOnClickListener { fetchShot() }
        btnCog.setOnClickListener { toggleSettings() }
        btnHeadpat.setOnClickListener { headpat() }
        ivAvatarBig.setImageResource(R.drawable.malo_avatar)
        startIdleMotion()
        btnChat.setOnClickListener { showPane(0) }
        btnTasks.setOnClickListener { showPane(1); applyTasksLast = true }
        btnHome.setOnClickListener { showPane(2); refreshHome() }
        btnLink.setOnClickListener { toggleLink() }
        tvBundle.text = BundleStore(this).summary()
        btnCarry.setOnClickListener { travel("pull") }
        btnDeliver.setOnClickListener { travel("push") }
        btnModeLinked.setOnClickListener { setMode("linked") }
        btnModeLocal.setOnClickListener { setMode("local", retry = true) }   // explicit tap always retries a crashed load
        btnDownload.setOnClickListener { startModelDownload() }

        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }

        setMode(getSharedPreferences("malo", MODE_PRIVATE).getString("mode", "linked") ?: "linked")
        showPane(0)
        bumpQueue()
        handler.postDelayed(pollLoop, 1500)
        handler.postDelayed(modelPoll, 1000)

        // replay forensics: an abrupt end (kill/SIGSEGV) or a Java crash last run?
        if (!prevCrash.isNullOrBlank()) {
            appendChat("last crash:\n" + prevCrash.takeLast(900), false)
            runCatching { java.io.File(dbg, "crash.txt")
                .renameTo(java.io.File(dbg, "crash.${System.currentTimeMillis()}.bak")) }
        } else if (prevBoot != null && !prevBoot.contains("clean")) {
            appendChat("last run ended abruptly at: $prevBoot", false)
        }
    }

    /** Breadcrumb of how far this run got - read back after an uncatchable kill. */
    private fun crumb(s: String) { runCatching { java.io.File(filesDir, "dbg/boot.txt").writeText(s) } }

    /** Keeps the model status line honest while a download or load is in flight. */
    private val modelPoll = object : Runnable {
        override fun run() {
            if (getSharedPreferences("malo", MODE_PRIVATE).getString("mode", "linked") == "local") updateModelState()
            handler.postDelayed(this, 1000)
        }
    }

    override fun onResume() {
        super.onResume()
        updateLinkButton()
    }

    // ---- link / status ------------------------------------------------------

    private val pollLoop = object : Runnable {
        override fun run() {
            if (linked) doPoll()
            handler.postDelayed(this, 4000)
        }
    }

    private fun connect() {
        client.host = etHost.text.toString()
        client.token = etToken.text.toString()
        linked = false
        setStatus(null, "connecting…")
        Thread {
            val r = client.get("/health")
            runOnUiThread {
                when {
                    !r.netOk -> setStatus(false, "unreachable at ${client.host}")
                    r.status == 401 -> setStatus(false, "bad token")
                    r.status in 200..299 -> {
                        linked = true
                        setStatus(true, "linked · ${client.host}")
                        refreshHome()
                        doPoll()
                    }
                    else -> setStatus(false, "HTTP ${r.status}")
                }
            }
        }.start()
    }

    private fun setStatus(online: Boolean?, text: String) {
        tvStatus.text = text
        tvDot.setTextColor(when (online) {
            true -> 0xFF9FE89F.toInt()
            false -> 0xFFE89F9F.toInt()
            null -> 0xFF7C5CD6.toInt()
        })
    }

    private fun toggleSettings() {
        val showing = getSharedPreferences("malo", MODE_PRIVATE).getBoolean("settings_open", false)
        showPane(if (showing) lastTab else 3)
    }

    /** Which surface pane was visible before settings opened — lets cog behave as a toggling overlay. */
    private var lastTab = 0
    @Volatile private var thinking = false

    private fun setBrain(s: String?) {
        tvBrain.text = s ?: when (local.state) {
            "loading" -> "waking…"
            else -> if (thinking) "thinking…" else local.state.ifBlank { "idle" }
        }
    }

    // ---- idle motion rig ----------------------------------------------------
    // Same soul as the home desktop rig: slow breathing scale, lazy sway, bob.
    // A still portrait reads as a photo; a moving one reads as her. Headpats add
    // a decaying bounce on top of the loop - one update listener owns every
    // transform so animators never fight over properties.
    private var patBounce = 0f

    private fun startIdleMotion() {
        val a = android.animation.ValueAnimator.ofFloat(0f, (2.0 * Math.PI).toFloat())
        a.duration = 6600L
        a.repeatCount = android.animation.ValueAnimator.INFINITE
        a.interpolator = android.view.animation.LinearInterpolator()
        a.addUpdateListener {
            val t = it.animatedValue as Float
            ivAvatarBig.pivotX = ivAvatarBig.width / 2f
            ivAvatarBig.pivotY = ivAvatarBig.height * 0.9f
            val br = kotlin.math.sin(t)
            ivAvatarBig.scaleY = 1f + 0.011f * br
            ivAvatarBig.scaleX = 1f - 0.007f * br
            ivAvatarBig.rotation = 1.2f * kotlin.math.sin(t * 0.52f + 1f)
            patBounce *= 0.93f
            if (patBounce < 0.01f) patBounce = 0f
            ivAvatarBig.translationY = 2.4f * kotlin.math.sin(t * 1.79f) - 26f * patBounce
        }
        a.start()
    }

    private fun bouncePat() { patBounce = 1f }

    /** Headpat — a gentle positive-reinforcement turn. LOCAL: Mini-MalO replies warmly and the
     *  affectionate exchange enters her history, conditioning later turns. LINKED: routes to home MalO. */
    private fun headpat() {
        setBrain("pats…")
        bouncePat()
        if (getSharedPreferences("malo", MODE_PRIVATE).getString("mode", "linked") == "local") {
            when (local.state) {
                "ready" -> Unit
                else -> { appendChat("(give her a headpat once she's awake)", false); setBrain(null); return }
            }
            if (!local.hasIdentity) {
                appendChat(LocalModel.SLEEPING, false); setBrain(null); return
            }
            btnHeadpat.isEnabled = false
            Thread {
                val reply = runCatching { local.pat() }.fold({ it }, { "model hiccup: ${it.message}" })
                runOnUiThread {
                    btnHeadpat.isEnabled = true; thinking = false; setBrain(null)
                    appendChat(reply, false)   // no per-message avatar — she lives in the rail now
                }
            }.start()
        } else {
            deliver("msg", JSONObject().put("text", "*headpats*"))
            setBrain(null); tvStatus.text = "sent headpats to home MalO"
        }
    }

    private fun showPane(which: Int) {
        if (which != 3 && which in 0..2) lastTab = which
        val settingsOpen = which == 3
        getSharedPreferences("malo", MODE_PRIVATE).edit().putBoolean("settings_open", settingsOpen).apply()
        paneChat.visibility = if (which == 0) View.VISIBLE else View.GONE
        paneSettings.visibility = if (which == 3) View.VISIBLE else View.GONE
        paneTasks.visibility = if (which == 1) View.VISIBLE else View.GONE
        paneHome.visibility = if (which == 2) View.VISIBLE else View.GONE
        val on = 0xFF7C5CD6.toInt(); val off = 0xFF2A2735.toInt()
        btnChat.setBackgroundColor(if (which == 0) on else off)
        btnTasks.setBackgroundColor(if (which == 1) on else off)
        btnHome.setBackgroundColor(if (which == 2) on else off)
        if (!settingsOpen && !linked) tvStatus.text = "offline"
    }

    private fun toggleLink() {
        if (!linked) return
        val prefs = getSharedPreferences("malo", MODE_PRIVATE)
        if (prefs.getBoolean("svc_on", false)) LinkService.stop(this) else LinkService.start(this)
        handler.postDelayed({ updateLinkButton() }, 800)
    }

    private fun updateLinkButton() {
        val on = getSharedPreferences("malo", MODE_PRIVATE).getBoolean("svc_on", false)
        btnLink.text = if (on) "link on" else "link off"
    }

    // ---- linked / local mode --------------------------------------------------

    private fun setMode(m: String, retry: Boolean = false) {
        getSharedPreferences("malo", MODE_PRIVATE).edit().putString("mode", m).apply()
        val on = 0xFF7C5CD6.toInt(); val off = 0xFF2A2735.toInt()
        btnModeLinked.setBackgroundColor(if (m == "linked") on else off)
        btnModeLocal.setBackgroundColor(if (m == "local") on else off)
        ivAvatarBig.setImageResource(if (m == "local") R.drawable.malo_avatar_mini else R.drawable.malo_avatar)
        if (m != "local") {
            tvModel.text = ""
            btnDownload.visibility = View.GONE
            Thread { local.free() }.start()   // give the ~2 GB back when not in use
            return
        }
        updateModelState()
        if (!store.file().exists()) {
            tvModel.text = "no model on phone yet — get it below (~1.2 GB)"
            btnDownload.visibility = View.VISIBLE
            return
        }
        btnDownload.visibility = View.GONE
        // Previous run died mid-load (OOM-kill can't be caught): don't auto-reload on every
        // launch — that's a crash loop. Ask for an explicit tap instead, and say where it died.
        val stale = local.staleLoadPhase(this)
        if (!retry && stale != null) {
            tvModel.text = "last start died loading model ($stale) — tap local to try again"
            return
        }
        if (local.state != "ready" && local.state != "loading") {
            crumb("ensureLoaded start stale=$stale")
            Thread {
                local.ensureLoaded(this)
                crumb("model load done state=${local.state}")
                runOnUiThread { updateModelState() }
            }.start()
        } else crumb("mode=local state=${local.state}")
    }

    private fun updateModelState() {
        tvModel.text = when (local.state) {
            "ready" -> "v0.5-lora · qwen3-1.7b-q4 · mind " +
                (if (local.hasIdentity) "✓ ${local.promptChars}c" else "✗ no bundle - pull me") +
                (if (local.loraLoaded) " · voice ✓" else "")
            "loading" -> "waking mini-malo…"
            else -> if (store.percent in 0..99) "model ${store.percent}%" else local.state
        }
    }

    /** Carry/deliver the malo-bundle on a worker thread with progress lines. */
    private var travelling = false
    private fun travel(kind: String) {
        if (travelling) return
        travelling = true
        btnCarry.isEnabled = false; btnDeliver.isEnabled = false
        tvBundle.text = "$kind starting..."
        crumb("travel $kind start")
        Thread {
            val store = BundleStore(this)
            val res = if (kind == "pull") store.pull { d, t, p ->
                handler.post { tvBundle.text = "$d/$t $p" }
            } else store.push { d, t, p ->
                handler.post { tvBundle.text = "$d/$t $p" }
            }
            handler.post {
                tvBundle.text = res.fold({ "carried: $it" }, { "failed: ${it.message}" })
                btnCarry.isEnabled = true; btnDeliver.isEnabled = true; travelling = false
            }
        }.start()
    }

    private fun startModelDownload() {
        btnDownload.isEnabled = false
        store.start { ok ->
            runOnUiThread {
                btnDownload.isEnabled = true
                if (ok) {
                    local.clearLoadMarker(this@MainActivity)   // fresh model — no stale crash phase may block the auto-load
                    setMode("local")                           // model landed → wake her up
                } else tvModel.text = store.lastError ?: "download failed"
            }
        }
    }

    // ---- polling ------------------------------------------------------------

    private var applyTasksLast = true

    private fun doPoll() {
        if (polling) return
        polling = true
        Thread {
            val mr = client.get("/msgs?since=$lastMsgIdx")
            val tr = client.get("/tasks")
            var flushRes: Pair<Int, String>? = null
            if (mr.netOk && mr.status in 200..299 && client.queuedCount() > 0) {
                flushRes = client.flush()
            }
            runOnUiThread {
                polling = false
                when {
                    !mr.netOk -> setStatus(false, "offline — will retry")
                    mr.status == 401 -> setStatus(false, "bad token")
                    mr.status in 200..299 -> applyMsgs(mr.body)
                }
                if (tr.netOk && tr.status in 200..299) applyTasks(tr.body)
                if (flushRes != null) bumpQueue(flushRes)
            }
        }.start()
    }

    private fun applyMsgs(body: String) {
        try {
            val j = JSONObject(body)
            var last = j.optInt("last", 0)
            if (last < lastMsgIdx) lastMsgIdx = 0 // outbox rotated under us; resync from top
            val arr = j.getJSONArray("outbox")
            for (i in 0 until arr.length()) appendChat(arr.getString(i), false)
            lastMsgIdx = j.optInt("last", lastMsgIdx)
            getSharedPreferences("malo", MODE_PRIVATE).edit().putInt("lastmsg", lastMsgIdx).apply()
        } catch (e: Exception) {
        }
    }

    private fun applyTasks(body: String) {
        try {
            val j = JSONObject(body)
            if (!applyTasksLast && j.optInt("seq", -1) == lastSeq) return
            applyTasksLast = false
            lastSeq = j.optInt("seq")
            tasksList.removeAllViews()
            val arr = j.getJSONArray("tasks")
            if (arr.length() == 0) {
                addTaskRow("(no tasks yet — queue one below)", 0xFFB8B2CC.toInt(), null)
                return
            }
            for (i in 0 until arr.length()) {
                val t = arr.getJSONObject(i)
                val s = t.optString("status", "?")
                addTaskRow("#${t.optInt("id")} · $s — ${t.optString("title", "")}", colorFor(s),
                    if (t.optString("last_note").isEmpty()) null else t.optString("last_note"))
            }
        } catch (e: Exception) {
        }
    }

    private fun colorFor(s: String): Int = when (s) {
        "queued" -> 0xFFE8D49F.toInt()
        "running", "blocked" -> 0xFF9FC2E8.toInt()
        "done" -> 0xFF9FE89F.toInt()
        else -> 0xFFE89F9F.toInt()
    }

    // ---- rendering ----------------------------------------------------------

    /** One chat row. v2: avatars moved off the message line — MalO's portrait now lives in the
     *  bottom-left rail, so rows are plain bubbles (hers left-aligned, mine right). */
    private fun appendChat(text: String, me: Boolean) {
        val row = LinearLayout(this)
        row.orientation = LinearLayout.HORIZONTAL
        val lp = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        lp.topMargin = dp(3); lp.bottomMargin = dp(3)
        row.layoutParams = lp

        if (me) {
            row.addView(View(this), LinearLayout.LayoutParams(dp(48), 0))   // keep a little left gutter for balance
        }

        val tv = TextView(this)
        tv.text = text
        tv.setPadding(dp(10), dp(6), dp(10), dp(6))
        if (me) {
            tv.setBackgroundColor(0xFF4B3D78.toInt())
            tv.gravity = Gravity.END
        } else {
            tv.setBackgroundColor(0xFF2A2735.toInt())
        }
        tv.setTextColor(0xFFE8E4F0.toInt())
        tv.textSize = 14f
        row.addView(tv, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

        chatLog.addView(row)
        chatScroll.post { chatScroll.fullScroll(ScrollView.FOCUS_DOWN) }
    }

    private fun addTaskRow(title: String, color: Int, note: String?) {
        val tv = TextView(this)
        tv.text = title
        tv.setTextColor(color)
        tv.textSize = 14f
        tv.setPadding(0, dp(6), 0, dp(2))
        tasksList.addView(tv)
        if (note != null) {
            val tn = TextView(this)
            tn.text = "    $note"
            tn.setTextColor(0xFFB8B2CC.toInt())
            tn.textSize = 12f
            tasksList.addView(tn)
        }
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    // ---- actions ------------------------------------------------------------

    private fun sendMsg() {
        val t = etMsg.text.toString().trim()
        if (t.isEmpty()) return
        etMsg.setText("")
        appendChat(t, true)
        if (getSharedPreferences("malo", MODE_PRIVATE).getString("mode", "linked") == "local") localReply(t)
        else deliver("msg", JSONObject().put("text", t))
    }

    /** LOCAL mode: answer from the on-device model. Worker-thread inference, main-thread UI. */
    private fun localReply(t: String) {
        when (local.state) {
            "ready" -> Unit
            "loading" -> appendChat("(still waking up — give her a second)", false)
            else -> if (!store.file().exists()) {
                appendChat("no model on this phone yet — hit “get model” in the mode row.", false)
            } else {
                appendChat("model hiccup: ${local.state.removePrefix("error: ")}", false)
            }
        }
        if (local.state != "ready") return
        if (!local.hasIdentity) { appendChat(LocalModel.SLEEPING, false); return }
        btnSend.isEnabled = false; thinking = true; setBrain("thinking…")
        tvStatus.text = "mini-malo is chewing…"
        Thread {
            val reply = runCatching { local.chat(t) }.fold({ it }, { "model hiccup: ${it.message}" })
            runOnUiThread {
                btnSend.isEnabled = true; thinking = false
                if (getSharedPreferences("malo", MODE_PRIVATE).getString("mode", "linked") == "local") tvStatus.text = "mini-malo · local"
                setBrain(null)
                appendChat(reply, false)   // no per-message avatar — she lives in the rail now
            }
        }.start()
    }

    override fun onDestroy() {
        super.onDestroy()
        crumb("exited cleanly")
        runCatching { local.free() }   // release model RAM when the activity dies
    }

    private fun queueTask() {
        val title = etTaskTitle.text.toString().trim()
        if (title.isEmpty()) return
        val detail = etTaskDetail.text.toString().trim()
        etTaskTitle.setText(""); etTaskDetail.setText("")
        deliver("task", JSONObject().put("title", title).put("detail", detail))
    }

    /** POST now; if the link is down, keep it in the offline queue. */
    private fun deliver(kind: String, payload: JSONObject) {
        if (!linked) {
            client.queue(kind, payload)
            bumpQueue()
            return
        }
        Thread {
            val path = if (kind == "task") "/tasks" else "/msg"
            val r = client.postJson(path, payload)
            runOnUiThread {
                if (!r.netOk || r.status !in 200..299) {
                    client.queue(kind, payload)
                    bumpQueue()
                }
            }
        }.start()
    }

    private fun bumpQueue(flushed: Pair<Int, String>? = null) {
        val n = client.queuedCount()
        if (n > 0) {
            tvQueue.visibility = View.VISIBLE
            tvQueue.text = "$n queued" + (flushed?.second?.let { " · $it" } ?: "")
        } else {
            tvQueue.visibility = View.GONE
        }
    }

    private fun refreshHome() {
        if (!linked) return
        Thread {
            val h = client.get("/health")
            val s = client.get("/state")
            runOnUiThread {
                tvHealth.text = if (h.netOk && h.status in 200..299) h.body else "(unreachable)"
                tvState.text = if (s.netOk && s.status in 200..299) s.body.take(3000) else ""
            }
        }.start()
    }

    private fun fetchShot() {
        btnShot.isEnabled = false
        btnShot.text = "fetching…"
        Thread {
            val b = client.getBytes("/shot")
            runOnUiThread {
                btnShot.isEnabled = true
                btnShot.text = "fetch screenshot from home"
                if (b == null) tvState.text = "(no shot — link down or bad token)"
                else ivShot.setImageBitmap(BitmapFactory.decodeByteArray(b, 0, b.size))
            }
        }.start()
    }
}
