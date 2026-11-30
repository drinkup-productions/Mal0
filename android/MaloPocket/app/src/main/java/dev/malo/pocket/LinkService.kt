package dev.malo.pocket

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import org.json.JSONObject

/**
 * Foreground "link" service: while the user toggles it on, polls /tasks every
 * 6 s and mirrors active-task progress into a persistent notification, so task
 * updates keep coming even when the app is in the background. Chat delivery is
 * left to the activity (it owns the message cursor); this service never writes
 * to shared cursors, so the two can run concurrently without duplication.
 */
class LinkService : Service() {

    companion object {
        const val CH = "malo"
        const val ID = 1

        fun start(ctx: Context) {
            ctx.startForegroundService(Intent(ctx, LinkService::class.java))
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, LinkService::class.java))
        }
    }

    @Volatile private var running = false
    private var thread: Thread? = null
    private var lastLine = ""

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureChannel()
        prefs().edit().putBoolean("svc_on", true).apply()
        startForeground(ID, notif("Pocket MalO", "linking…"))
        if (!running) {
            running = true
            thread = Thread(::loop).also { it.start() }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        thread?.interrupt()
        prefs().edit().putBoolean("svc_on", false).apply()
        super.onDestroy()
    }

    private fun prefs() = getSharedPreferences("malo", Context.MODE_PRIVATE)

    private fun loop() {
        val c = MaloClient(this)
        while (running) {
            try {
                Thread.sleep(6000)
                if (!running) break

                var active: String? = null
                val tr = c.get("/tasks")
                if (tr.netOk && tr.status in 200..299) {
                    val arr = JSONObject(tr.body).getJSONArray("tasks")
                    for (i in 0 until arr.length()) { // oldest active first (creation order)
                        val t = arr.getJSONObject(i)
                        val s = t.optString("status", "")
                        if (s == "queued" || s == "running" || s == "blocked") {
                            val note = t.optString("last_note").ifEmpty { t.optString("title", "") }
                            active = "task ${t.optInt("id")} · $s — $note"
                            break
                        }
                    }
                }
                val hr = c.get("/health")
                val up = if (hr.netOk && hr.status in 200..299) "home up" else "home down"
                notifyNow("Pocket MalO", (active ?: "linked · $up — open app for chat").take(160))
            } catch (e: InterruptedException) {
                break
            } catch (e: Exception) {
                // keep looping; next tick retries
            }
        }
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel(CH, "MalO link", NotificationManager.IMPORTANCE_LOW))
        }
    }

    private fun notif(title: String, text: String): Notification =
        Notification.Builder(this, CH)
            .setContentTitle(title)
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setOngoing(true)
            .build()

    private fun notifyNow(title: String, text: String) {
        if (text == lastLine) return
        lastLine = text
        getSystemService(NotificationManager::class.java).notify(ID, notif(title, text))
    }
}
