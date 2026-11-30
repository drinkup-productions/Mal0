package dev.malo.pocket

import android.content.Context
import java.io.File

/**
 * On-device Mini-MalO brain — llama.cpp via JNI (LOCAL mode).
 * Every public method must be called off the main thread.
 */
class LocalModel {

    companion object {
        const val MODEL_FILE = "qwen3-1.7b-q4_k_m.gguf"
        const val MODEL_URL =
            "https://huggingface.co/mradermacher/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B.Q4_K_M.gguf"

        private const val N_CTX = 2048      // system prompt + ~12 short turns on a 1.7B model
        private const val MAX_MSGS = 24     // hard cap on (system + history) messages

        /** Shown when the model runs but no bundle has been pulled — this body is empty. */
        const val SLEEPING = "I'm not in this phone yet — open the link pane and pull me."
    }

    /** idle | loading | ready | error:<msg> */
    @Volatile var state: String = "idle"
        private set

    private val history = ArrayList<Pair<String, String>>()   // (role, text); system excluded
    private var loadedPath: String? = null

    /** System prompt in force for chat(): built from the carried bundle on every
     *  ensureLoaded. Empty until a bundle lands — an APK ships no self anymore,
     *  so no bundle means this body is asleep (hasIdentity=false). */
    @Volatile private var systemPrompt: String = ""

    /** Bundle dir captured at load; null until first ensureLoaded. */
    private var bundleDir: File? = null

    /** Size of the identity prompt in force — shown in the status line so a
     *  silent persona-load failure can never hide again. */
    @Volatile var promptChars = 0
        private set

    /** True only when PocketPersona found the real persona in the bundle. */
    @Volatile var hasIdentity = false
        private set

    /** True when the trained voice adapter (bundle lora/) was attached at load. */
    @Volatile var loraLoaded = false
        private set

    /** dlopen failure captured at loadLibrary time — surfaced by ensureLoaded so the UI shows the real cause. */
    @Volatile private var libError: String? = null

    init {
        runCatching { System.loadLibrary("malo") }.onFailure { e ->
            libError = "lib load failed: ${e.message ?: e.javaClass.simpleName}"
        }
    }

    fun modelFile(ctx: Context): File = File(ctx.filesDir, "models/$MODEL_FILE")

    fun hasModel(ctx: Context): Boolean = modelFile(ctx).length() > 0L

    private fun markerFile(ctx: Context) = File(ctx.filesDir, "models/load_progress.txt")

    /** Phase of the load a previous run died in (SIGKILLed mid-load), or null if none/finished. */
    fun staleLoadPhase(ctx: Context): String? {
        val s = try { markerFile(ctx).readText().trim() } catch (e: Exception) { return null }
        return if (s.isEmpty() || s == "ready") null else s
    }

    private fun writeMarker(ctx: Context, phase: String) {
        runCatching { markerFile(ctx).writeText(phase + "\n") }
    }

    fun clearLoadMarker(ctx: Context) = runCatching { markerFile(ctx).delete() }

    /** Load (or keep) the model. Worker thread only. Never throws — a dead worker
     *  thread would leave state stuck at "loading" forever. */
    fun ensureLoaded(ctx: Context) {
        val dir = File(ctx.filesDir, "malo-bundle/files")
        bundleDir = dir
        val pp = PocketPersona.build(dir)
        systemPrompt = pp ?: ""
        promptChars = systemPrompt.length
        hasIdentity = pp != null
        val p = modelFile(ctx).absolutePath
        if (state == "ready" && loadedPath == p) return
        val le = libError
        if (le != null) { writeMarker(ctx, le); state = "error: $le"; return }   // dlopen failed — surface the real cause before any native call
        free()
        state = "loading"
        try {
            // Free RAM/disk at load start — the numbers that explain an OOM kill later.
            // Probe is isolated: API 36 renamed MemoryInfo.memAvailable → availMem, so on a
            // ≤35 device this throws NoSuchFieldError and we fall back to -1 rather than aborting the load.
            val (freeMB, totalMB) = runCatching {
                val am = ctx.getSystemService(Context.ACTIVITY_SERVICE) as android.app.ActivityManager
                val mi = android.app.ActivityManager.MemoryInfo()
                am.getMemoryInfo(mi)
                (mi.availMem / 1048576L) to (mi.totalMem / 1048576L)
            }.getOrDefault(-1L to -1L)
            val diskFreeMB = modelFile(ctx).parentFile?.freeSpace?.let { it / 1048576L } ?: -1L
            val lora = File(ctx.filesDir, "malo-bundle/files/lora/malo-lora.gguf")
            val loraPath = if (lora.length() > 0L) lora.absolutePath else null
            writeMarker(ctx, "start freeMemMB=$freeMB totalMemMB=$totalMB diskFreeMB=$diskFreeMB")
            val err = nativeInit(p, N_CTX, markerFile(ctx).absolutePath, loraPath)
            if (err.isEmpty()) {
                writeMarker(ctx, "ready")
                state = "ready"
                loadedPath = p
                loraLoaded = loraPath != null
            } else {
                state = "error: $err"
                loadedPath = null
            }
        } catch (t: Throwable) {      // OOM, UnsatisfiedLinkError, anything — surface it, don't die silently
            state = "error: ${t.javaClass.simpleName}: ${t.message ?: t}"
            loadedPath = null
        }
    }

    /** Headpat — a gentle positive-reinforcement turn, phrased as an in-world event so her
     *  affectionate reply enters history and conditions later turns. Worker thread only. */
    fun pat(): String {
        check(state == "ready") { "model not ready: $state" }
        return chat("(you reach out and give Mini-MalO a soft, slow headpat behind the ears — she feels warm and appreciated)")
    }

    /** One user turn. Worker thread only. Returns MalO's reply text. */
    fun chat(userText: String): String {
        check(state == "ready") { "model not ready: $state" }
        if (!hasIdentity) return SLEEPING
        history.add("user" to userText)
        while (1 + history.size > MAX_MSGS) history.removeAt(0)

        val m = 1 + history.size
        val roles = arrayOfNulls<String>(m)
        val texts = arrayOfNulls<String>(m)
        roles[0] = "system"
        // Identity prompt + per-question memory retrieval: a 1.7B skims system
        // prompts, so matching bundle passages ride right above the reply slot.
        texts[0] = systemPrompt + (bundleDir?.let { d ->
            PocketPersona.retrieve(d, userText)
                ?.let { "\n\n## From your notes - they fit this question\n$it" } ?: ""
        } ?: "")
        for (i in 0 until history.size) {
            roles[i + 1] = history[i].first
            texts[i + 1] = history[i].second
        }
        val reply = nativeChat(roles, texts).trim()
        if (!reply.isEmpty()) history.add("assistant" to reply)
        return reply
    }

    /** Release model memory (~2 GB resident while loaded). Worker thread only. */
    fun free() {
        if (state == "idle") return
        runCatching { nativeFree() }
        state = "idle"
        loadedPath = null
        loraLoaded = false
        history.clear()
    }

    private external fun nativeInit(path: String, nCtx: Int, progPath: String, loraPath: String?): String
    private external fun nativeChat(roles: Array<String?>, texts: Array<String?>): String
    private external fun nativeFree()
}
