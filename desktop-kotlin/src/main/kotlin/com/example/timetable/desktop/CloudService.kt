package com.example.timetable.desktop

/**
 * 官网云端同步：注册、快照上传、手机指令轮询全部由核心（net.cloud.*）在后台线程完成，
 * 这里只负责触发与把核心状态翻译成界面文案。
 */
object CloudService {
    @Volatile
    var status: String = "未启用"

    @Volatile
    var pairedPhones: Int = 0

    fun tick() {
        try {
            val config = NativeCore.call("net.cloud.config").asMap()
            if (!config.flag("enabled")) {
                status = "未启用"
                pairedPhones = 0
                return
            }
            NativeCore.call("net.cloud.start")
            val info = NativeCore.call("net.cloud.status").asMap()
            pairedPhones = info.num("phones")
            status = statusText(info)
        } catch (e: Exception) {
            status = "云端暂不可用：${e.message?.take(80)}"
        }
    }

    fun bindPhone(phoneId: String): String = runCatching {
        NativeCore.call("net.cloud.bind_phone", linkedMapOf("phone_id" to phoneId.trim()))
    }.fold(
        onSuccess = { data ->
            "已发起绑定请求（${data.asMap().str("requestId").ifBlank { "等待手机确认" }}）"
        },
        onFailure = { "绑定失败：${it.message?.take(120)}" },
    )

    private fun statusText(info: Map<*, *>): String {
        if (!info.flag("enabled")) return "未启用"
        val phones = info.num("phones")
        if (phones > 0) return "已连接 · $phones 台手机"
        if (info.str("device_id").isBlank()) return "已注册到官网后端，等待手机绑定"
        if (!info.flag("reachable") && info.str("last_error").isNotBlank()) {
            return "云端暂不可用：${info.str("last_error").take(80)}"
        }
        return "已注册，等待手机绑定"
    }
}
