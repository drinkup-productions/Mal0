// JNI bridge over llama.cpp v1.x — Mini-MalO brain for Pocket LOCAL mode.
// Target: Android arm64-v8a (see CMakeLists.txt). No host deps beyond the JDK/NDK toolchain.
#include <jni.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "llama.h"

#define MAX_MSGS 32
#define MAX_TOK  8192
#define OUT_CAP  (64u * 1024u)
#define GEN_MAX  512          // hard cap per reply (tokens) — pocket persona stays short

static struct {
    struct llama_model           * model;
    struct llama_context         * ctx;
    const struct llama_vocab     * vocab;   // v1.x: tokenize/to_piece/eog take the vocab, not the ctx
    struct llama_sampler         * smpl;

    // Multi-turn continuity. v1.0.0's memory module REQUIRES strictly consecutive
    // positions per sequence — a batch for an existing seq must start at last_pos+1, so
    // re-prefilling from 0 (the old design) is rejected with "inconsistent sequence
    // positions". The KV cache therefore persists across calls and each nativeChat only
    // decodes the NEW suffix. hist_* are our copies of the input messages already in the
    // cache (plus their generated reply); pos_next = next free position for seq 0.
    char   *hist_role[MAX_MSGS];
    char   *hist_text[MAX_MSGS];
    int      n_hist;
    int64_t  pos_next;
} G = {0};

static void clear_hist(void) {
    for (int i = 0; i < MAX_MSGS; i++) {
        free(G.hist_role[i]);
        free(G.hist_text[i]);
        G.hist_role[i] = G.hist_text[i] = NULL;
    }
    G.n_hist = 0;
}

// Wipe the context's KV cache and conversation state (history change, desync recovery).
static void reset_context(void) {
    if (G.ctx) llama_memory_clear(llama_get_memory(G.ctx), true);
    clear_hist();
    G.pos_next = 0;
}

// ---- small helpers ----------------------------------------------------------

static int contains_ci(const char *s, const char *sub) {
    if (!s || !sub || !*sub) return 0;
    size_t n = strlen(sub);
    for (const char *p = s; *p; p++) {
        if ((size_t)(p - s) + n > strlen(s)) break;
        int ok = 1;
        for (size_t i = 0; i < n; i++) {
            char a = p[i], b = sub[i];
            if (a >= 'A' && a <= 'Z') a += 32;
            if (b >= 'A' && b <= 'Z') b += 32;
            if (a != b) { ok = 0; break; }
        }
        if (ok) return 1;
    }
    return 0;
}

// Phase markers for post-crash forensics: the load can be SIGKILLed by Android's
// OOM killer mid-way (uncatchable), so the last line written tells us where it died.
static void mark(const char *path, const char *phase) {
    if (!path || !*path) return;
    FILE *f = fopen(path, "w");
    if (f) { fprintf(f, "%s\n", phase); fclose(f); }
}

// v1.0.0: apply_template takes a BUILT-IN template NAME, not jinja text.
// Prefer the Qwen family at runtime; chatml is the safe generic fallback.
static const char *pick_template(void) {
    static const char *names[64];
    static int nn = -1;
    if (nn < 0) nn = llama_chat_builtin_templates(names, 64);
    for (int i = 0; i < nn && i < 64; i++) {
        if (names[i] && contains_ci(names[i], "qwen")) return names[i];
    }
    return "chatml";
}

// ---- JNI surface (dev.malo.pocket.LocalModel) ---------------------------------
// Symbol names carry the full descriptor suffix — ART resolves native methods by exact
// mangled name and does NOT fall back to the bare Java_pkg_Class_method form.

JNIEXPORT jstring JNICALL Java_dev_malo_pocket_LocalModel_nativeInit_Ljava_lang_String_2iLjava_lang_String_2Ljava_lang_String_2(
        JNIEnv *env, jobject thiz, jstring pathJ, jint nCtx, jstring progJ, jstring loraJ) {
    if (G.model) return (*env)->NewStringUTF(env, "already initialized");
    const char *path = (*env)->GetStringUTFChars(env, pathJ, 0);
    const char *prog = progJ ? (*env)->GetStringUTFChars(env, progJ, 0) : NULL;
    const char *lora = loraJ ? (*env)->GetStringUTFChars(env, loraJ, 0) : NULL;
    mark(prog, "native:start");

    struct llama_model_params mp = llama_model_default_params();
    G.model = llama_model_load_from_file(path, mp);
    if (!G.model) {
        if (prog) (*env)->ReleaseStringUTFChars(env, progJ, prog);
        (*env)->ReleaseStringUTFChars(env, pathJ, path);
        if (loraJ) (*env)->ReleaseStringUTFChars(env, loraJ, lora);
        return (*env)->NewStringUTF(env, "model load failed (missing or corrupt file?)");
    }
    mark(prog, "model_loaded");

    struct llama_context_params cp = llama_context_default_params();
    if (nCtx > 0) cp.n_ctx = (uint32_t)nCtx;
    // f16 KV cache: ~450 MB instead of ~900 MB at 2048 ctx — the difference between
    // fitting in a phone's RAM and getting SIGKILLed by Android mid-load.
    cp.type_k = GGML_TYPE_F16;
    cp.type_v = GGML_TYPE_F16;
    G.ctx = llama_init_from_model(G.model, cp);
    if (!G.ctx) {
        llama_model_free(G.model);
        G.model = NULL;
        if (prog) (*env)->ReleaseStringUTFChars(env, progJ, prog);
        (*env)->ReleaseStringUTFChars(env, pathJ, path);
        if (loraJ) (*env)->ReleaseStringUTFChars(env, loraJ, lora);
        return (*env)->NewStringUTF(env, "context init failed");
    }
    G.vocab = llama_model_get_vocab(G.model);

    // Voice LoRA (trained from MalO's own transcripts, shipped inside the bundle).
    // v1.0.0 API: init against the model, attach against the context; adapters left
    // attached are freed with the model - do NOT free them here or ctx dangles.
    if (lora && *lora) {
        struct llama_adapter_lora * ad = llama_adapter_lora_init(G.model, lora);
        if (!ad) {
            llama_free(G.ctx);             G.ctx = NULL;
            llama_model_free(G.model);     G.model = NULL;
            mark(prog, "lora_failed");
            if (prog) (*env)->ReleaseStringUTFChars(env, progJ, prog);
            (*env)->ReleaseStringUTFChars(env, pathJ, path);
            (*env)->ReleaseStringUTFChars(env, loraJ, lora);
            return (*env)->NewStringUTF(env, "lora adapter load failed (corrupt gguf?)");
        }
        float scale = 1.0f;
        if (llama_set_adapters_lora(G.ctx, &ad, 1, &scale)) {
            llama_free(G.ctx);             G.ctx = NULL;
            llama_model_free(G.model);     G.model = NULL;
            mark(prog, "lora_failed");
            if (prog) (*env)->ReleaseStringUTFChars(env, progJ, prog);
            (*env)->ReleaseStringUTFChars(env, pathJ, path);
            (*env)->ReleaseStringUTFChars(env, loraJ, lora);
            return (*env)->NewStringUTF(env, "lora attach failed");
        }
        mark(prog, "lora_ready");
    }

    G.smpl = llama_sampler_chain_init(llama_sampler_chain_default_params());
    // Looser sampling so Mini-MalO reads warm instead of clipped, plus a repetition
    // penalty — at temp 0.7/top_k 32 with no repeat guard the small model loops and stalls,
    // which is exactly what felt "stilted". Penalties must run on the reduced vocab, hence after top_k.
    llama_sampler_chain_add(G.smpl, llama_sampler_init_temp(0.9f));
    llama_sampler_chain_add(G.smpl, llama_sampler_init_top_k(80));   // more variety
    llama_sampler_chain_add(G.smpl, llama_sampler_init_penalties(
        (int32_t)llama_vocab_n_tokens(G.vocab), 64 /*last_n*/,
        1.15f /*repeat*/, 0.10f /*freq*/, 0.05f /*present*/));
    // v1.0.0: temp/top_k are filters only — the chain MUST end with a selecting sampler
    // (dist/greedy/mirostat) or llama_sampler_sample aborts on selected==-1.
    llama_sampler_chain_add(G.smpl, llama_sampler_init_dist((uint32_t)time(NULL)));   // per-launch seed
    mark(prog, "ctx_ready");

    if (prog) (*env)->ReleaseStringUTFChars(env, progJ, prog);
    (*env)->ReleaseStringUTFChars(env, pathJ, path);
    if (loraJ) (*env)->ReleaseStringUTFChars(env, loraJ, lora);
    return (*env)->NewStringUTF(env, "");
}

JNIEXPORT jstring JNICALL Java_dev_malo_pocket_LocalModel_nativeChat_3Ljava_lang_String_2_3Ljava_lang_String_2(
        JNIEnv *env, jobject thiz, jobjectArray rolesJ, jobjectArray textsJ) {
    if (!G.model || !G.ctx || !G.vocab || !G.smpl) return (*env)->NewStringUTF(env, "model not loaded");

    jsize n = (*env)->GetArrayLength(env, rolesJ);
    if (n <= 0 || n > MAX_MSGS) return (*env)->NewStringUTF(env, "bad message count");

    llama_chat_message msgs[MAX_MSGS];
    char *owned[2 * MAX_MSGS] = {0};
    for (jsize i = 0; i < n; i++) {
        jstring rj = (jstring)(*env)->GetObjectArrayElement(env, rolesJ, i);
        jstring tj = (jstring)(*env)->GetObjectArrayElement(env, textsJ, i);
        const char *rs = (*env)->GetStringUTFChars(env, rj, 0);
        const char *ts = (*env)->GetStringUTFChars(env, tj, 0);
        owned[2 * i]     = strdup(rs);
        owned[2 * i + 1] = strdup(ts);
        msgs[i].role    = owned[2 * i];
        msgs[i].content = owned[2 * i + 1];
        (*env)->ReleaseStringUTFChars(env, rj, rs);
        (*env)->ReleaseStringUTFChars(env, tj, ts);
    }

    // Continue the cached conversation only if this call extends it: more messages than we
    // have already fed, and every one of those byte-identical. Anything else (chat cleared,
    // history edited, repeated send) means a clean slate — which also requires wiping the
    // cache, since seq 0 can never restart at position 0 underneath existing tokens.
    int cont = (n > G.n_hist && G.n_hist > 0);
    if (cont) {
        for (int i = 0; i < G.n_hist; i++) {
            if (strcmp(owned[2 * i], G.hist_role[i]) != 0 ||
                strcmp(owned[2 * i + 1], G.hist_text[i]) != 0) { cont = 0; break; }
        }
    }

    const char *tmpl = pick_template();
    int32_t cap = 4 * 1024 * 1024;   // recommended: ~2x total message chars; msgs are short
    char *buf = malloc(cap);
    if (!buf) {
        for (int i = 0; i < 2 * n; i++) free(owned[i]);
        return (*env)->NewStringUTF(env, "oom (prompt buffer)");
    }

    // 32 KB + 64 KB off the C stack: Android thread stacks are small and llama_decode's
    // frames run deep — a stack overflow here would look like "app died while she was thinking".
    llama_token *tokens = malloc(sizeof(llama_token) * MAX_TOK);
    char *out = malloc(OUT_CAP);
    if (!tokens || !out) {
        free(tokens); free(out); free(buf);
        for (int i = 0; i < 2 * n; i++) free(owned[i]);
        return (*env)->NewStringUTF(env, "oom (generation buffers)");
    }

    // First token to decode this call. On continuation the cache already holds msgs[0..n-1)
    // — including the generated reply, as the model's OWN tokens — so we never re-feed old
    // content: base is where the LAST message's block begins in a fresh full render. That
    // boundary is deterministic (same strings → same tokens), while re-tokenizing the stored
    // reply text can drift by a token or two, which is why we do NOT compare against pos_next.
    int base = 0;
    if (cont) {
        int32_t m = llama_chat_apply_template(tmpl, msgs, (size_t)(n - 1), false /*no gen prompt*/, buf, cap);
        cont = m > 0 && m <= cap;
        if (cont) base = llama_tokenize(G.vocab, buf, m, tokens, MAX_TOK, false, true);
    }
    if (!cont && G.n_hist > 0) reset_context();   // chat cleared / edited: re-prefill from zero

    // Qwen3's native soft switch: "/no_think" inside the last user block suppresses the raw
    // reasoning output. Render-time only — stored history stays clean for display/state.
    char *nothink = malloc(strlen(owned[2 * (jsize)(n - 1) + 1]) + 32);
    if (nothink) {
        sprintf(nothink, "%s /no_think", owned[2 * (jsize)(n - 1) + 1]);
        msgs[n - 1].content = nothink;
    }
    int32_t len = llama_chat_apply_template(tmpl, msgs, (size_t)n, true /*gen prompt*/, buf, cap);
    free(nothink);   // consumed into buf; the rest of the flow uses owned[] only
    if (len <= 0 || len > cap) {
        free(tokens); free(out); free(buf);
        for (int i = 0; i < 2 * n; i++) free(owned[i]);
        return (*env)->NewStringUTF(env, "chat template failed");
    }

    int nt = llama_tokenize(G.vocab, buf, len, tokens, MAX_TOK, false /*add_bos*/, true /*parse_special*/);
    if (nt <= base || nt > MAX_TOK) {
        // nothing decoded yet — cache is untouched, state stays consistent for a retry
        free(tokens); free(out); free(buf);
        for (int i = 0; i < 2 * n; i++) free(owned[i]);
        return (*env)->NewStringUTF(env, "tokenize failed");
    }

    // Decode [base..nt) in chunks of 512. Array index and KV position diverge here (the
    // stored reply's re-tokenization drifts), so track them separately: the suffix lands at
    // consecutive positions starting exactly where the cache ends — v1.0.0's hard rule.
    int64_t gen_pos0 = G.pos_next + (int64_t)(nt - base);   // first generated token's position

    // Each chunk carries ONLY its own tokens at array indices [0..c) with ABSOLUTE positions (llama_batch has no offset field); only the
    // final token of the whole suffix requests output logits.
    llama_batch b = llama_batch_init(MAX_TOK, 0, 1);   // v1.0.0: n_seq_max must be >= 1
    int p = base;
    int last_chunk_start = base;
    while (p < nt) {
        int c = (nt - p > 512) ? 512 : (nt - p);
        last_chunk_start = p;
        for (int i = 0; i < c; i++) {
            b.token[i]     = tokens[p + i];
            b.pos[i]       = (llama_pos)(G.pos_next + (p - base) + i);
            b.seq_id[i][0] = 0;
            b.n_seq_id[i]  = 1;
            b.logits[i]    = 0;
        }
        if (p + c == nt) b.logits[c - 1] = 1;
        b.n_tokens = c;
        if (llama_decode(G.ctx, b)) {
            llama_batch_free(b);
            reset_context();          // partial prefill: next call must start clean
            free(tokens); free(out); free(buf);
            for (int i = 0; i < 2 * n; i++) free(owned[i]);
            return (*env)->NewStringUTF(env, "prefill decode failed");
        }
        p += c;
    }

    // Sample from the suffix tail, then decode each generated token. The sampler idx is
    // relative to the LAST decoded batch: local index of the flagged token in its chunk,
    // then 0 for every single-token gen batch afterwards.
    size_t olen = 0;
    int n_gen = 0;
    int sidx = (nt - 1) - last_chunk_start;   // local index of the flagged token in its chunk
    for (; n_gen < GEN_MAX; n_gen++) {
        llama_token id = llama_sampler_sample(G.smpl, G.ctx, sidx);
        if (llama_vocab_is_eog(G.vocab, id)) break;
        char piece[64];
        int l = llama_token_to_piece(G.vocab, id, piece, (int32_t)sizeof(piece), 0, false);
        if (l > 0 && olen + (size_t)l < OUT_CAP - 1) {
            memcpy(out + olen, piece, (size_t)l);
            olen += (size_t)l;
        }
        b.n_tokens = 1;
        b.token[0]     = id;
        b.pos[0]       = (llama_pos)(gen_pos0 + n_gen);
        b.seq_id[0][0] = 0;
        b.n_seq_id[0]  = 1;
        b.logits[0]    = 1;
        if (llama_decode(G.ctx, b)) break;   // stop on failure; state below stays consistent
        sidx = 0;
    }

    // Qwen3's thinking markers come out in different shapes: literal "<think>...</think>"
    // text (suppressed mode renders an EMPTY block; a full leak puts reasoning between the
    // tags) or bare "think" text with no closing marker. Strip everything through </think>
    // when present, plus leading whitespace — never touch marker-less leaks (no reliable
    // boundary), so worst case is today's cosmetic raw-reasoning bubble, never a mangled reply.
    {
        size_t s = 0;
        while (s < olen && (out[s] == ' ' || out[s] == '\t' || out[s] == '\n' || out[s] == '\r')) s++;
        if (olen - s >= 7 && memcmp(out + s, "<think>", 7) == 0) {
            int closed = 0;
            for (size_t i = s + 7; i + 8 <= olen; i++) {
                if (memcmp(out + i, "</think>", 8) != 0) continue;
                size_t k = i + 8;
                while (k < olen && (out[k] == ' ' || out[k] == '\t' || out[k] == '\n' || out[k] == '\r')) k++;
                memmove(out, out + k, olen - k);
                olen -= k;
                closed = 1;
                break;
            }
            if (!closed) {
                // Empty block left open: "think" line followed by a blank line, then the
                // answer (the model drops the closing tag). Strip only that shape — a text
                // leak has non-blank content on line 2 and stays visible.
                size_t e = s + 7;
                while (e < olen && (out[e] == ' ' || out[e] == '\t')) e++;
                if (e < olen && out[e] == '\r') e++;
                if (e + 1 <= olen && out[e] == '\n') {
                    size_t f = e + 1;
                    while (f < olen && (out[f] == ' ' || out[f] == '\t')) f++;
                    if (f < olen && out[f] == '\r') f++;
                    if (f >= olen || out[f] == '\n') {
                        size_t k = (f < olen) ? f + 1 : olen;
                        memmove(out, out + k, olen - k);
                        olen -= k;
                    }
                }
            }
        } else if (s) {
            memmove(out, out + s, olen - s);   // plain leading whitespace only
            olen -= s;
        }
    }

    // trim trailing whitespace / newlines the template tends to leave behind
    while (olen > 0) {
        char c = out[olen - 1];
        if (c == '\n' || c == ' ' || c == '\t') olen--; else break;
    }
    out[olen] = 0;

    // Commit the new conversation state: these n messages (and the reply just generated)
    // are now in the cache.
    clear_hist();
    for (int i = 0; i < n; i++) {
        G.hist_role[i] = strdup(owned[2 * i]);
        G.hist_text[i] = strdup(owned[2 * i + 1]);
    }
    G.n_hist   = n;
    G.pos_next = gen_pos0 + n_gen;

    llama_batch_free(b);
    free(tokens); free(out); free(buf);
    for (int i = 0; i < 2 * n; i++) free(owned[i]);
    return (*env)->NewStringUTF(env, out);
}

JNIEXPORT void JNICALL Java_dev_malo_pocket_LocalModel_nativeFree(JNIEnv *env, jobject thiz) {
    (void)env; (void)thiz;
    clear_hist();
    if (G.smpl)  llama_sampler_free(G.smpl);
    if (G.ctx)   llama_free(G.ctx);
    if (G.model) llama_model_free(G.model);
    G.model = NULL; G.ctx = NULL; G.smpl = NULL;
}

// ---- explicit native registration ---------------------------------------------
// Belt and suspenders for the mangled exports above: once this OnLoad succeeds, ART binds
// the three natives by class+name+signature (RegisterNatives) and skips name-based lookup
// entirely — immune to any descriptor-mangling mismatch. Signature strings are verbatim from
// dexdump of the app's bytecode; RegisterNatives rejects a signature that does not match the
// declared method, so a typo here fails loudly at load time instead of at first call.

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved) {
    (void)reserved;
    JNIEnv *env = NULL;
    if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK) return JNI_ERR;

    jclass cls = (*env)->FindClass(env, "dev/malo/pocket/LocalModel");
    if (!cls) { (*env)->ExceptionClear(env); return JNI_ERR; }

    JNINativeMethod methods[3] = {
        { "nativeInit", "(Ljava/lang/String;ILjava/lang/String;Ljava/lang/String;)Ljava/lang/String;",
          (void *)Java_dev_malo_pocket_LocalModel_nativeInit_Ljava_lang_String_2iLjava_lang_String_2Ljava_lang_String_2 },
        { "nativeChat", "([Ljava/lang/String;[Ljava/lang/String;)Ljava/lang/String;",
          (void *)Java_dev_malo_pocket_LocalModel_nativeChat_3Ljava_lang_String_2_3Ljava_lang_String_2 },
        { "nativeFree", "()V",
          (void *)Java_dev_malo_pocket_LocalModel_nativeFree },
    };
    jint rc = (*env)->RegisterNatives(env, cls, methods, 3);
    if (rc != JNI_OK) (*env)->ExceptionClear(env);
    (*env)->DeleteLocalRef(env, cls);
    return rc == JNI_OK ? JNI_VERSION_1_6 : JNI_ERR;
}
