package dev.malo.pocket

import android.content.Context
import android.net.Uri
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * MALO-BUNDLE v1 carrier: pulls/pushes MalO's identity bundle over MaloLink.
 * Files land in filesDir/malo-bundle/{manifest.json,files/<path>}.
 * Resume = any file already present with a matching sha256 is skipped.
 */
class BundleStore(ctx: Context) {

    private val prefs = ctx.getSharedPreferences("malo", Context.MODE_PRIVATE)
    private val host get() = prefs.getString("host", "10.20.1.63:8377") ?: ""
    private val token get() = prefs.getString("token", "") ?: ""
    private val root = File(ctx.filesDir, "malo-bundle")

    fun summary(): String = runCatching {
        val m = File(root, "manifest.json")
        if (!m.exists()) return "no bundle carried yet"
        val o = JSONObject(m.readText())
        val n = o.getInt("files"); val bytes = filesTotal()
        "%d files, %.1f MB from %s".format(n, bytes / 1e6, o.optString("host"))
    }.getOrElse { "bundle unreadable: ${it.message}" }   // NEVER throw at startup - a corrupt manifest must not crash-loop the app

    private fun filesTotal(): Long {
        val dir = File(root, "files"); if (!dir.exists()) return 0L
        return dir.walkTopDown().filter { it.isFile }.map { it.length() }.sum()
    }

    /** Pull the bundle from the linked host. [progress] gets (done,total,path). */
    fun pull(progress: (Int, Int, String) -> Unit): Result<String> = runCatching {
        val manifest = http("GET", "/bundle/manifest", null, null)
            ?: error("no manifest (server has none or unreachable)")
        val o = JSONObject(String(manifest))
        val files = o.getJSONArray("files")
        root.mkdirs(); File(root, "manifest.json").writeBytes(manifest)
        var done = 0
        for (i in 0 until files.length()) {
            val e = files.getJSONObject(i)
            val rel = e.getString("path"); val sha = e.getString("sha256")
            val dst = File(File(root, "files"), rel.replace('/', File.separatorChar))
            done++
            if (dst.exists() && dst.length() == e.getLong("size") && shaOf(dst) == sha) {
                progress(done, files.length(), "$rel (cached)"); continue
            }
            val data = http("GET", "/bundle/" + encPath(rel), null, null)
                ?: error("fetch failed: $rel")
            if (sha256(data) != sha) error("sha mismatch: $rel")
            dst.parentFile?.mkdirs(); dst.writeBytes(data)
            progress(done, files.length(), rel)
        }
        // the move: claim the lease for the phone and put the source to sleep.
        // bundle endpoints stay open there (answering machine); messages bounce.
        postJson("/claim", org.json.JSONObject()
            .put("id", "phone").put("action", "handoff"))
        postJson("/dormant", org.json.JSONObject().put("on", true).put("id", "phone"))
        "carried ${files.length()} files - source put to sleep"
    }

    private fun postJson(path: String, obj: JSONObject): Boolean = try {
        val con = URL("http://$host$path").openConnection() as HttpURLConnection
        con.requestMethod = "POST"
        con.connectTimeout = 8000; con.readTimeout = 15000
        con.doOutput = true
        con.setRequestProperty("X-Malo-Token", token)
        con.setRequestProperty("Content-Type", "application/json")
        con.outputStream.use { it.write(obj.toString().toByteArray()) }
        val code = con.responseCode
        con.disconnect()
        code in 200..299
    } catch (e: Exception) { false }

    /** Push the carried bundle to the linked host (a fresh MaloLink = new home). */
    fun push(progress: (Int, Int, String) -> Unit): Result<String> = runCatching {
        val m = File(root, "manifest.json")
        if (!m.exists()) error("nothing carried - press carry me first")
        val o = JSONObject(m.readText()); val files = o.getJSONArray("files")
        http("PUT", "/bundle/manifest.json", m.readBytes(), "application/json")
            ?: error("manifest push failed")
        var done = 0
        for (i in 0 until files.length()) {
            val rel = files.getJSONObject(i).getString("path")
            val src = File(File(root, "files"), rel.replace('/', File.separatorChar))
            if (!src.exists()) error("missing local file: $rel")
            http("PUT", "/bundle/" + encPath(rel), src.readBytes(), "application/octet-stream", shaOf(src))
                ?: error("push rejected (sha?): $rel")
            done++; progress(done, files.length(), rel)
        }
        "delivered ${files.length()} files to $host"
    }

    private fun encPath(rel: String): String =
        rel.split('/').joinToString("/") { Uri.encode(it) }

    private fun http(method: String, path: String, body: ByteArray?, ctype: String?, sha: String? = null): ByteArray? {
        val con = URL("http://$host$path").openConnection() as HttpURLConnection
        return try {
            con.requestMethod = method
            con.connectTimeout = 8000; con.readTimeout = 60000
            con.setRequestProperty("X-Malo-Token", token)
            if (sha != null) con.setRequestProperty("x-sha256", sha)
            if (body != null) {
                con.doOutput = true
                if (ctype != null) con.setRequestProperty("Content-Type", ctype)
                con.setFixedLengthStreamingMode(body.size)
                con.outputStream.use { it.write(body) }
            }
            val code = con.responseCode
            if (code in 200..299) con.inputStream.readBytes() else null
        } catch (e: Exception) {
            null
        } finally {
            con.disconnect()
        }
    }

    private fun shaOf(f: File): String =
        MessageDigest.getInstance("SHA-256").digest(f.readBytes()).toHex()

    private fun sha256(b: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(b).toHex()

    private fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it) }
}
