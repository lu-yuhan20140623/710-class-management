// C ABI：Windows（DLL，ctypes 加载）与 Android（JNI 包装）共用同一入口。
// 约定：所有入参/出参都是 UTF-8 JSON 字符串；tt_call 返回的指针必须由 tt_free 释放。
#ifndef TT_CAPI_H
#define TT_CAPI_H

#if defined(_WIN32)
#  ifdef TT_BUILD_DLL
#    define TT_API __declspec(dllexport)
#  else
#    define TT_API __declspec(dllimport)
#  endif
#else
#  define TT_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

// 初始化数据根目录（Windows：程序安装目录；Android：应用私有 files 目录）
// 返回 0 表示成功
TT_API int tt_init(const char* data_root_utf8);

// 调用动作。请求：{"action":"store.schedule.get","args":{...}}
// 响应：{"ok":true,"data":...} / {"ok":false,"error":{"code":"...","message":"..."}}
TT_API const char* tt_call(const char* request_json);

// 释放 tt_call 返回的字符串
TT_API void tt_free(const char* text);

// 核心版本号
TT_API const char* tt_version(void);

// 已注册的动作清单（JSON 字符串，同样需要 tt_free）
TT_API const char* tt_actions(void);

#ifdef __cplusplus
}
#endif

#endif  // TT_CAPI_H
