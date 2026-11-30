package dev.malo.pocket

import android.content.Context
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

/** Downloads Mini-MalO's GGUF into app storage. Resume-aware (Range), progress in percent. */
class ModelStore(private val ctx: Context) {

    @Volatile var downloading = false; private set
    /** 0..99 while running, 100 done, -1 idle/unknown rate */
    @Volatile var percent = -1; private set
    @Volatile var lastError: String? = null

    fun file(): File = File(ctx.filesDir, "models/${LocalModel.MODEL_FILE}")

    /** Start (or resume) the download. [onDone] fires on a worker thread with the success flag. */
    fun start(onDone: (Boolean) -> Unit) {
        if (downloading) return
        downloading = true
        percent = -1
        lastError = null
        Thread {
            val ok = runCatching { download() }
                .fold({ true }, { e -> lastError = e.message ?: "download failed"; false })
            percent = if (ok) 100 else -1
            downloading = false
            onDone(ok)
        }.start()
    }

    private fun download() {
        val f = file()
        f.parentFile?.mkdirs()
        val part = File(f.path + ".part")
        var have = if (part.exists()) part.length() else 0L

        var con: HttpURLConnection? = null
        try {
            for (attempt in 1..2) {                          // one retry after a 416 stale-part reset
                con = URL(LocalModel.MODEL_URL).openConnection() as HttpURLConnection
                con!!.setConnectTimeout(15_000)
                con!!.setReadTimeout(60_000)                 // slow mobile links: stall surfaces in a minute
                if (have > 0) con!!.setRequestProperty("Range", "bytes=$have-")
                when (con!!.responseCode) {
                    200, 206 -> break                        // fresh start or resume accepted
                    416 -> { part.delete(); have = 0L }      // stale .part → full restart on next attempt
                    else -> throw IllegalStateException("HTTP ${con!!.responseCode} from model host")
                }
            }

            val c = con!!
            val remLen = c.contentLengthLong                 // remaining bytes (or -1)
            val total = if (remLen > 0) have + remLen else Long.MAX_VALUE

            val os = FileOutputStream(part, have > 0)        // append when resuming
            try {
                val buf = ByteArray(64 * 1024)
                var readTotal = have
                var lastUi = 0L
                while (true) {
                    val nread = c.inputStream.read(buf)
                    if (nread < 0) break
                    os.write(buf, 0, nread)
                    readTotal += nread
                    val now = System.currentTimeMillis()
                    if (total != Long.MAX_VALUE && now - lastUi > 250) {
                        percent = ((readTotal * 100L) / total).toInt().coerceIn(0, 99)
                        lastUi = now
                    }
                }
            } finally {
                os.close()
            }
        } catch (e: Exception) {
            con?.disconnect()
            throw e                                          // .part kept for resume on next press
        }

        if (!part.renameTo(f)) {                             // exFAT rename quirks: nuke + retry once
            f.delete()
            if (!part.renameTo(f)) throw IllegalStateException("final rename failed")
        }
    }
}
