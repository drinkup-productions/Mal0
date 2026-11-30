package dev.malo.pocket

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Thin HTTP client for the malolink server (token auth, LAN only). */
class MaloClient(private val ctx: Context) {

    private val prefs = ctx.getSharedPreferences("malo", Context.MODE_PRIVATE)

    var host: String
        get() = prefs.getString("host", "10.20.1.63:8377") ?: "10.20.1.63:8377"
        set(v) { prefs.edit().putString("host", v.trim()).apply() }

    var token: String
        get() = prefs.getString("token", "") ?: ""
        set(v) { prefs.edit().putString("token", v.trim()).apply() }

    data class Resp(val netOk: Boolean, val status: Int, val body: String)

    private fun base(): String {
        val h = host.trim().removeSuffix("/")
        return if (h.startsWith("http://") || h.startsWith("https://")) h else "http://$h"
    }

    fun get(path: String): Resp = req("GET", path, null)

    fun postJson(path: String, obj: JSONObject): Resp = req("POST", path, obj.toString())

    /** GET returning raw bytes (screenshots). Null on any failure. */
    fun getBytes(path: String): ByteArray? {
        return try {
            val conn = URL(base() + path).openConnection() as HttpURLConnection
            conn.connectTimeout = 3000
            conn.readTimeout = 15000
            conn.setRequestProperty("X-Malo-Token", token)
            if (conn.responseCode !in 200..299) {
                conn.disconnect(); null
            } else {
                conn.inputStream.use { it.readBytes() }
            }
        } catch (e: Exception) {
            null
        }
    }

    private fun req(method: String, path: String, jsonBody: String?): Resp {
        return try {
            val conn = URL(base() + path).openConnection() as HttpURLConnection
            conn.connectTimeout = 3000
            conn.readTimeout = 8000
            conn.requestMethod = method
            conn.setRequestProperty("X-Malo-Token", token)
            if (jsonBody != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(jsonBody.toByteArray()) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader()?.use { it.readText() } ?: ""
            Resp(true, code, body)
        } catch (e: Exception) {
            Resp(false, 0, "")
        }
    }

    // ---- offline out-queue --------------------------------------------------

    private fun loadQ(): JSONArray = try {
        JSONArray(prefs.getString("outq", "[]"))
    } catch (e: Exception) {
        JSONArray()
    }

    private fun saveQ(a: JSONArray) {
        prefs.edit().putString("outq", a.toString()).apply()
    }

    /** Remember something to deliver when the link comes back. */
    fun queue(kind: String, payload: JSONObject) {
        val a = loadQ()
        a.put(JSONObject().put("kind", kind).put("p", payload))
        saveQ(a)
    }

    fun queuedCount(): Int = loadQ().length()

    /** Flush oldest-first while online. Returns (flushed, why-stopped). */
    @Synchronized
    fun flush(): Pair<Int, String> {
        val a = loadQ()
        var i = 0
        var done = 0
        while (i < a.length()) {
            val e = a.getJSONObject(i)
            val kind = e.optString("kind", "msg")
            val payload: JSONObject = e.optJSONObject("p") ?: JSONObject()
            val r = if (kind == "task") postJson("/tasks", payload) else postJson("/msg", payload)
            if (!r.netOk) return done to "offline"
            if (r.status !in 200..299) return done to "HTTP ${r.status}"
            a.remove(i)
            done++
        }
        saveQ(a)
        return done to "ok"
    }
}
