package com.example.timetable.teacher

/**
 * 需要手机确认的操作（重置密钥等）：队列、过期回收都在 C++ 核心（net.lan.*approval*）里，
 * 结构与 Python 版一致，Kotlin 侧只负责转发。
 */
object Approvals {
    fun submit(kind: String, title: String, detail: String = ""): Map<String, Any?> =
        NativeCore.tryCall(
            "net.lan.submit_approval",
            linkedMapOf("kind" to kind, "title" to title, "detail" to detail),
        ).asMap()

    fun pending(): List<Map<String, Any?>> =
        NativeCore.tryCall("net.lan.pending_approvals").asList().map { it.asMap() }

    fun status(id: String): String {
        val value = NativeCore.tryCall("net.lan.approval_status", linkedMapOf("id" to id)) as? String
        return if (value.isNullOrBlank()) "missing" else value
    }

    fun decide(id: String, approve: Boolean): Boolean =
        NativeCore.tryCall(
            "net.lan.decide_approval",
            linkedMapOf("id" to id, "approve" to approve),
        ) == true
}
