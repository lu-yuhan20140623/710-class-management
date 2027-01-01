package com.example.timetable.teacher

/**
 * 官网云端同步：注册、DH 协商、AES-GCM 加解密、快照上传与手机指令拉取全部在 C++ 核心
 * （net.cloud.*），Kotlin 侧只保留常量与状态展示文案。
 */
object CloudService {
    /** 主域：不可达或 5xx 时核心会自动切到兜底域。 */
    const val BASE_PRIMARY = "https://20261120-class-management.top"
    const val BASE_FALLBACK = "https://710-class-management.pages.dev"

    @Volatile
    var status: String = "未启用"

    @Volatile
    var pairedPhones: Int = 0

    private fun statusMap(): Map<String, Any?> = NativeCore.tryCall("net.cloud.status").asMap()

    /** 由前台服务周期调用：核心服务幂等启动，随后刷新状态文案。 */
    fun tick() {
        NativeCore.tryCall("net.cloud.start")
        val data = statusMap()
        pairedPhones = data.num("phones")
        val error = data.str("last_error")
        status = when {
            !data.flag("enabled") -> "未启用"
            error.isNotBlank() -> "云端暂不可用：${error.take(80)}"
            pairedPhones > 0 -> "已连接 · $pairedPhones 台手机"
            else -> "已注册，等待手机绑定"
        }
    }

    fun bindPhone(phoneId: String, replace: Boolean = false): String = try {
        NativeCore.call(
            "net.cloud.bind_phone",
            linkedMapOf("phone_id" to phoneId.trim(), "replace" to replace),
        )
        "已发起绑定请求（等待手机确认）"
    } catch (e: NativeException) {
        "绑定失败：${e.message}"
    }
}
