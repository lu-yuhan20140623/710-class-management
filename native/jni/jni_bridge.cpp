// JNI 桥：把 C++ 核心暴露给 Kotlin（Android 应用与 Windows 桌面版共用同一套 DLL/SO）。
// 约定与 C ABI 一致：入参/出参都是 UTF-8 JSON 字符串。
// Android 侧 HTTPS 由 Kotlin 的 HTTP 栈完成，通过 nativeInstallTransport() 注入实现。
#include <jni.h>

#include <string>
#include <vector>

#include "tt/api.hpp"
#include "tt/capi.h"
#include "tt/http.hpp"
#include "tt/json.hpp"
#include "tt/log.hpp"

namespace {

JavaVM* g_vm = nullptr;
jclass g_core_class = nullptr;      // Kotlin 侧 NativeCore 类（全局引用，用于 HTTP 回调）
jmethodID g_http_method = nullptr;  // static String httpRequest(String,String,String,String[],int)

std::string utf16_to_utf8(const std::u16string& text) {
    std::string out;
    out.reserve(text.size());
    for (std::size_t i = 0; i < text.size(); ++i) {
        unsigned int cp = static_cast<unsigned short>(text[i]);
        if (cp >= 0xD800 && cp <= 0xDBFF && i + 1 < text.size()) {
            unsigned int low = static_cast<unsigned short>(text[i + 1]);
            if (low >= 0xDC00 && low <= 0xDFFF) {
                cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00);
                ++i;
            }
        }
        if (cp <= 0x7F) {
            out.push_back(static_cast<char>(cp));
        } else if (cp <= 0x7FF) {
            out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else if (cp <= 0xFFFF) {
            out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else {
            out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        }
    }
    return out;
}

std::u16string utf8_to_utf16(const std::string& text) {
    std::u16string out;
    out.reserve(text.size());
    std::size_t i = 0;
    while (i < text.size()) {
        unsigned char ch = static_cast<unsigned char>(text[i]);
        unsigned int cp = 0;
        std::size_t extra = 0;
        if (ch < 0x80) {
            cp = ch;
        } else if ((ch & 0xE0) == 0xC0) {
            cp = ch & 0x1F;
            extra = 1;
        } else if ((ch & 0xF0) == 0xE0) {
            cp = ch & 0x0F;
            extra = 2;
        } else if ((ch & 0xF8) == 0xF0) {
            cp = ch & 0x07;
            extra = 3;
        } else {
            ++i;
            continue;
        }
        if (i + extra >= text.size()) break;
        for (std::size_t k = 1; k <= extra; ++k) {
            cp = (cp << 6) | (static_cast<unsigned char>(text[i + k]) & 0x3F);
        }
        i += extra + 1;
        if (cp <= 0xFFFF) {
            out.push_back(static_cast<char16_t>(cp));
        } else {
            cp -= 0x10000;
            out.push_back(static_cast<char16_t>(0xD800 + (cp >> 10)));
            out.push_back(static_cast<char16_t>(0xDC00 + (cp & 0x3FF)));
        }
    }
    return out;
}

std::string from_jstring(JNIEnv* env, jstring text) {
    if (!text) return std::string();
    jsize length = env->GetStringLength(text);
    const jchar* chars = env->GetStringChars(text, nullptr);
    std::u16string utf16(reinterpret_cast<const char16_t*>(chars),
                         static_cast<std::size_t>(length));
    env->ReleaseStringChars(text, chars);
    return utf16_to_utf8(utf16);
}

jstring to_jstring(JNIEnv* env, const std::string& text) {
    const std::u16string utf16 = utf8_to_utf16(text);
    return env->NewString(reinterpret_cast<const jchar*>(utf16.data()),
                          static_cast<jsize>(utf16.size()));
}

jint impl_init(JNIEnv* env, jstring data_root) {
    const std::string root = from_jstring(env, data_root);
    return static_cast<jint>(tt_init(root.c_str()));
}

jstring impl_call(JNIEnv* env, jstring request) {
    const std::string req = from_jstring(env, request);
    const char* raw = tt_call(req.c_str());
    std::string reply = raw ? raw : std::string("{\"ok\":false,\"error\":{\"code\":\"internal\",\"message\":\"核心无响应\"}}");
    if (raw) tt_free(raw);
    return to_jstring(env, reply);
}

jstring impl_actions(JNIEnv* env) {
    const char* raw = tt_actions();
    std::string list = raw ? raw : std::string("[]");
    if (raw) tt_free(raw);
    return to_jstring(env, list);
}

// Kotlin 侧 httpRequest 返回 {"status":200,"body":"..."} 或 {"status":0,"error":"..."}
tt::http::Response jni_transport(const std::string& method, const std::string& url,
                                 const std::string& body,
                                 const std::map<std::string, std::string>& headers,
                                 int timeout_ms) {
    tt::http::Response response;
    if (!g_vm || !g_core_class || !g_http_method) {
        response.error = "JNI HTTP transport not installed";
        return response;
    }
    JNIEnv* env = nullptr;
    bool attached = false;
    // 两处签名在 NDK 与桌面 JDK 之间不一致：GetEnv 都是 void**，Attach 在 NDK 上是 JNIEnv**
    jint env_status = g_vm->GetEnv(reinterpret_cast<void**>(&env), JNI_VERSION_1_6);
    if (env_status != JNI_OK) {
#ifdef __ANDROID__
        jint attach_status = g_vm->AttachCurrentThread(&env, nullptr);
#else
        jint attach_status = g_vm->AttachCurrentThread(reinterpret_cast<void**>(&env), nullptr);
#endif
        if (attach_status != JNI_OK) {
            response.error = "attach thread failed";
            return response;
        }
        attached = true;
    }

    std::vector<std::string> flat;
    flat.reserve(headers.size() * 2);
    for (const auto& item : headers) {
        flat.push_back(item.first);
        flat.push_back(item.second);
    }
    jclass string_class = env->FindClass("java/lang/String");
    jobjectArray header_array = env->NewObjectArray(static_cast<jsize>(flat.size()), string_class,
                                                    nullptr);
    for (jsize i = 0; i < static_cast<jsize>(flat.size()); ++i) {
        jstring item = to_jstring(env, flat[static_cast<std::size_t>(i)]);
        env->SetObjectArrayElement(header_array, i, item);
        env->DeleteLocalRef(item);
    }

    jstring j_method = to_jstring(env, method);
    jstring j_url = to_jstring(env, url);
    jstring j_body = to_jstring(env, body);
    auto j_reply = static_cast<jstring>(env->CallStaticObjectMethod(
        g_core_class, g_http_method, j_method, j_url, j_body, header_array,
        static_cast<jint>(timeout_ms)));
    env->DeleteLocalRef(j_method);
    env->DeleteLocalRef(j_url);
    env->DeleteLocalRef(j_body);
    env->DeleteLocalRef(header_array);

    if (j_reply) {
        tt::Json parsed;
        if (tt::Json::try_parse(from_jstring(env, j_reply), &parsed, nullptr)) {
            response.status = static_cast<int>(parsed["status"].as_int(0));
            response.body = parsed["body"].as_string("");
            response.error = parsed["error"].as_string("");
        }
        env->DeleteLocalRef(j_reply);
    }
    if (attached) g_vm->DetachCurrentThread();
    return response;
}

void impl_install_transport(JNIEnv* env, jclass core_class) {
    if (g_core_class) {
        env->DeleteGlobalRef(g_core_class);
        g_core_class = nullptr;
        g_http_method = nullptr;
    }
    if (!core_class) return;
    g_core_class = static_cast<jclass>(env->NewGlobalRef(core_class));
    g_http_method = env->GetStaticMethodID(
        core_class, "httpRequest",
        "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;[Ljava/lang/String;I)Ljava/lang/String;");
    if (!g_http_method) {
        tt::log_warn("NativeCore.httpRequest 未找到，HTTPS 将不可用");
        return;
    }
    tt::http::set_transport(jni_transport);
}

}  // namespace

extern "C" JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM* vm, void*) {
    g_vm = vm;
    return JNI_VERSION_1_6;
}

// ---------- Android：com.example.timetable.NativeCore ----------
#define TT_JNI_WRAPPER(prefix)                                                             \
    extern "C" JNIEXPORT jint JNICALL prefix##_nativeInit(JNIEnv* env, jclass, jstring root) { \
        return impl_init(env, root);                                                       \
    }                                                                                      \
    extern "C" JNIEXPORT jstring JNICALL prefix##_nativeCall(JNIEnv* env, jclass, jstring req) { \
        return impl_call(env, req);                                                        \
    }                                                                                      \
    extern "C" JNIEXPORT jstring JNICALL prefix##_nativeActions(JNIEnv* env, jclass) {      \
        return impl_actions(env);                                                          \
    }                                                                                      \
    extern "C" JNIEXPORT void JNICALL prefix##_nativeInstallTransport(JNIEnv* env, jclass cls) { \
        impl_install_transport(env, cls);                                                   \
    }

TT_JNI_WRAPPER(Java_com_example_timetable_NativeCore)
TT_JNI_WRAPPER(Java_com_example_timetable_desktop_NativeCore)
TT_JNI_WRAPPER(Java_com_example_parent_NativeCore)
TT_JNI_WRAPPER(Java_com_example_timetable_teacher_NativeCore)
