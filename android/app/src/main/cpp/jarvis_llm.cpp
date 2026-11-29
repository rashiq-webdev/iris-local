// Jarvis's on-phone model (Qwen3 1.7B, GGUF) through llama.cpp v1.0.0: turns a spoken command into one action.
// The fixed instructions (the "prefix") are processed once and kept in the cache; each command only processes its
// own few words, and the reply is held to a grammar (always valid JSON), so a command takes about a second.
#include <jni.h>
#include <android/log.h>
#include <string>
#include <vector>
#include <mutex>
#include "llama.h"

#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "JarvisLLM", __VA_ARGS__)

struct Engine {
    llama_model *model = nullptr;
    llama_context *ctx = nullptr;
    const llama_vocab *vocab = nullptr;
    int n_prefix = 0;
    std::mutex lock;
};

static std::string jstr(JNIEnv *env, jstring s) {
    if (!s) return "";
    const char *chars = env->GetStringUTFChars(s, nullptr);
    std::string out(chars);
    env->ReleaseStringUTFChars(s, chars);
    return out;
}

static std::vector<llama_token> tokenize(const llama_vocab *vocab, const std::string &text) {
    int n = -llama_tokenize(vocab, text.c_str(), (int32_t) text.size(), nullptr, 0, false, true);
    std::vector<llama_token> tokens(n > 0 ? n : 0);
    if (n > 0) llama_tokenize(vocab, text.c_str(), (int32_t) text.size(), tokens.data(), n, false, true);
    return tokens;
}

// Feed tokens at the end of the cache, in chunks the context accepts.
static bool feed(Engine *e, std::vector<llama_token> &tokens) {
    const int chunk = 512;
    for (size_t i = 0; i < tokens.size(); i += chunk) {
        int n = (int) std::min((size_t) chunk, tokens.size() - i);
        llama_batch batch = llama_batch_get_one(tokens.data() + i, n);
        if (llama_decode(e->ctx, batch) != 0) return false;
    }
    return true;
}

extern "C" JNIEXPORT jlong JNICALL
Java_com_jarvis_local_LocalModel_nativeLoad(JNIEnv *env, jobject, jstring path, jint threads) {
    llama_backend_init();
    llama_model_params mparams = llama_model_default_params();
    mparams.n_gpu_layers = 0;  // CPU (ARM dot-product / i8mm kernels); no GPU backend built
    llama_model *model = llama_model_load_from_file(jstr(env, path).c_str(), mparams);
    if (!model) { LOG("model load failed"); return 0; }
    llama_context_params cparams = llama_context_default_params();
    cparams.n_ctx = 2048;
    cparams.n_batch = 512;
    cparams.n_threads = threads;
    cparams.n_threads_batch = threads;
    llama_context *ctx = llama_init_from_model(model, cparams);
    if (!ctx) { llama_model_free(model); LOG("context failed"); return 0; }
    auto *e = new Engine();
    e->model = model; e->ctx = ctx; e->vocab = llama_model_get_vocab(model);
    return reinterpret_cast<jlong>(e);
}

// The fixed instructions: processed once, then reused by every command.
extern "C" JNIEXPORT jboolean JNICALL
Java_com_jarvis_local_LocalModel_nativeSetPrefix(JNIEnv *env, jobject, jlong handle, jstring prefix) {
    auto *e = reinterpret_cast<Engine *>(handle);
    if (!e) return false;
    std::lock_guard<std::mutex> guard(e->lock);
    llama_memory_seq_rm(llama_get_memory(e->ctx), 0, 0, -1);
    auto tokens = tokenize(e->vocab, jstr(env, prefix));
    if (!feed(e, tokens)) { e->n_prefix = 0; return false; }
    e->n_prefix = (int) tokens.size();
    LOG("prefix: %d tokens", e->n_prefix);
    return true;
}

// One command: drop the previous command from the cache (keep the prefix), add this one, generate under the grammar.
static jbyteArray bytes(JNIEnv *env, const std::string &s) {  // UTF-8 bytes (JNI's own string encoding differs)
    jbyteArray out = env->NewByteArray((jsize) s.size());
    env->SetByteArrayRegion(out, 0, (jsize) s.size(), reinterpret_cast<const jbyte *>(s.data()));
    return out;
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_com_jarvis_local_LocalModel_nativeGenerate(JNIEnv *env, jobject, jlong handle, jstring suffix, jstring grammar,
                                               jint max_tokens) {
    auto *e = reinterpret_cast<Engine *>(handle);
    if (!e || e->n_prefix == 0) return bytes(env, "");
    std::lock_guard<std::mutex> guard(e->lock);
    llama_memory_seq_rm(llama_get_memory(e->ctx), 0, e->n_prefix, -1);
    auto tokens = tokenize(e->vocab, jstr(env, suffix));
    if ((int) tokens.size() + e->n_prefix + max_tokens > (int) llama_n_ctx(e->ctx) || !feed(e, tokens))
        return bytes(env, "");

    llama_sampler *chain = llama_sampler_chain_init(llama_sampler_chain_default_params());
    std::string rules = jstr(env, grammar);
    if (!rules.empty()) {
        llama_sampler *g = llama_sampler_init_grammar(e->vocab, rules.c_str(), "root");
        if (!g) { llama_sampler_free(chain); LOG("bad grammar"); return bytes(env, ""); }
        llama_sampler_chain_add(chain, g);
    }
    llama_sampler_chain_add(chain, llama_sampler_init_greedy());

    std::string out;
    char piece[256];
    for (int i = 0; i < max_tokens; i++) {
        llama_token token = llama_sampler_sample(chain, e->ctx, -1);  // also records it in the grammar
        if (llama_vocab_is_eog(e->vocab, token)) break;
        int n = llama_token_to_piece(e->vocab, token, piece, sizeof(piece), 0, false);
        if (n > 0) out.append(piece, n);
        llama_batch batch = llama_batch_get_one(&token, 1);
        if (llama_decode(e->ctx, batch) != 0) break;
    }
    llama_sampler_free(chain);
    return bytes(env, out);
}

extern "C" JNIEXPORT void JNICALL
Java_com_jarvis_local_LocalModel_nativeFree(JNIEnv *, jobject, jlong handle) {
    auto *e = reinterpret_cast<Engine *>(handle);
    if (!e) return;
    { std::lock_guard<std::mutex> guard(e->lock); }
    llama_free(e->ctx);
    llama_model_free(e->model);
    delete e;
}
