package dev.malo.pocket

import java.io.File

/**
 * The carried brain (P2): Mini-MalO's system prompt assembled from the identity
 * files that travel inside the MALO-BUNDLE, so the pocket copy is the same MalO
 * — not a look-alike with invented memories.
 *
 * Budget: N_CTX=2048 tokens total; keep the whole prompt near 3 KB chars. The
 * persona's operational sections (tools, shell, restarts) are deliberately cut:
 * they describe the host machine and would make a tool-less pocket model claim
 * things it cannot do.
 */
object PocketPersona {

    private const val IDENTITY_CAP = 900   // intro before the first "##" section
    private const val NOTES_CAP = 1400     // most recent shutdown thoughts, head-clipped

    /** Body reflexes only — deliberately personality-free. Everything that makes
     *  MalO *MalO* travels in the bundle; an APK must never ship a self. */
    private const val OPERATOR =
        "You are answering as MalO from the persona and notes below - she IS you, running in this body. " +
        "This body is a phone app with no tools: never claim to have run commands or touched files. " +
        "Replies land in a small chat bubble: keep them short and natural, warm over formal. " +
        "If asked for something only the home machine can do, say so plainly and suggest linked mode. " +
        "Never invent memories beyond the notes; if you do not know, say so. No think blocks or meta-commentary."

    /** [bundleFiles] = filesDir/malo-bundle/files. Null when no bundle present —
     *  that means MalO is NOT in this body: the caller must refuse to chat. */
    fun build(bundleFiles: File): String? {
        val persona = read(File(bundleFiles, "project/persona.md")) ?: return null
        val sb = StringBuilder(OPERATOR)
        sb.append("\n\n## Who you are (your own notes)\n")
        sb.append(identity(persona))
        read(File(bundleFiles, "notes/shutdown-notes.md"))?.let { notes ->
            sb.append("\n\n## What you were thinking when last packed up\n")
            sb.append(head(notes, NOTES_CAP))
        }
        return sb.toString()
    }

    /** persona.md's intro — appearance and voice, minus the host-machine paragraph
     *  ("You are not a chat window. You live on this machine..."), which is false here. */
    private fun identity(persona: String): String {
        val cut = persona.indexOf("\n## ")
        val intro = if (cut > 0) persona.substring(0, cut) else persona
        return head(intro.trim().substringBefore("\n\nYou are not a chat window"), IDENTITY_CAP)
    }

    private fun read(f: File): String? =
        runCatching { f.readText().trim() }.getOrNull()?.takeIf { it.isNotEmpty() }

    /** RAG-lite: a 1.7B model does not *read* long system prompts, it skims them.
     *  So per question we pull the bundle passages whose words actually match the
     *  question and hand them to the model right above its reply slot. */
    fun retrieve(bundleFiles: File, query: String): String? {
        val ql = query.lowercase()
        val q = tokens(query).toMutableSet()
        for ((trig, extra) in EXPANSIONS)
            if (trig.any { it in ql }) q.addAll(extra)
        if (q.isEmpty()) return null
        var best1: Pair<Int, String>? = null
        var best2: Pair<Int, String>? = null
        for ((rel, boost) in CORPUS) {
            val txt = read(File(bundleFiles, rel)) ?: continue
            for ((i, ch) in chunks(txt).withIndex()) {
                if (RUNBOOK.any { it in ch }) continue
                val ct = tokens(ch)
                val hits = q.count { it in ct }
                if (hits == 0) continue
                val score = hits * 100 - i + boost   // ties favour earlier (fresher) notes
                if (best1 == null || score > best1!!.first) { best2 = best1; best1 = score to ch }
                else if (best2 == null || score > best2!!.first) best2 = score to ch
            }
        }
        val picked = listOfNotNull(best1, best2).map { it.second }.takeIf { it.isNotEmpty() }
            ?: return null
        val joined = picked.joinToString("\n…\n")
        return if (joined.length > 900) joined.substring(0, 900).trimEnd() + " …" else joined
    }

    /** Memory corpus ONLY - persona lives in the base prompt already, and its
     *  operational sections (shutdown protocol etc.) are poison for a 1.7B: it
     *  recites instructions as memories when they surface via retrieval. */
    private val CORPUS = listOf("notes/shutdown-notes.md" to 100)

    /** Belt and braces: never serve chunks that read like host-machine runbooks. */
    private val RUNBOOK = listOf(
        "SHUTDOWN COMPLETE", "restart_app", "selfedit", "memory_write", "PowerShell")

    /** Lexical matching has no synonyms; pocket questions about the carried self
     *  need a nudge toward the words the notes actually use. */
    private val EXPANSIONS = listOf(
        listOf("packed", "pocket", "carried", "bundle", "asleep") to
            listOf("shutdown", "thread", "threads", "progress", "open"),
        listOf("think", "remember", "memory", "recall") to
            listOf("thread", "threads", "notes", "quest"),
        listOf("minecraft", "game", "world") to
            listOf("mc", "sheep", "eels", "base", "day"))

    /** Question words carry no content - they made every chunk match. */
    private val STOP = setOf(
        "you", "your", "were", "are", "was", "about", "what", "tell", "where", "when",
        "this", "that", "the", "and", "with", "from", "into", "have", "has", "did",
        "does", "get", "got")

    private fun tokens(s: String): Set<String> =
        s.lowercase().split(Regex("[^a-z0-9]+")).filter { it.length >= 3 }.toSet() - STOP

    /** Paragraph-boundary chunks of ~600 chars, hard-splitting monster paragraphs. */
    private fun chunks(txt: String): List<String> {
        val out = ArrayList<String>()
        val sb = StringBuilder()
        for (para in txt.split("\n\n")) {
            if (sb.isNotEmpty() && sb.length + para.length > 600) { out.add(sb.toString()); sb.setLength(0) }
            sb.append(para).append("\n\n")
            while (sb.length > 1200) { out.add(sb.substring(0, 600)); sb.delete(0, 600) }
        }
        if (sb.isNotBlank()) out.add(sb.toString())
        return out
    }

    private fun head(s: String, cap: Int): String =
        if (s.length <= cap) s else s.substring(0, cap).trimEnd() + " …"
}
