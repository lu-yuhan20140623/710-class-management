package com.example.timetable.desktop

/** 需要手机确认的操作（重置密钥等）交给核心统一管理（net.lan.*_approval）。 */
object Approvals {
    fun submit(kind: String, title: String, detail: String = ""): Map<String, Any?> =
        NativeCore.call(
            "net.lan.submit_approval",
            linkedMapOf("kind" to kind, "title" to title, "detail" to detail),
        ).asMap()

    fun pending(): List<Map<String, Any?>> =
        NativeCore.call("net.lan.pending_approvals").asList().map { it.asMap() }

    fun decide(id: String, approve: Boolean): Boolean =
        NativeCore.call(
            "net.lan.decide_approval",
            linkedMapOf("rid" to id, "approve" to approve),
        ) == true

    /** pending / approved / rejected / missing */
    fun status(id: String): String = runCatching {
        NativeCore.call("net.lan.approval_status", linkedMapOf("rid" to id))?.toString()
    }.getOrNull() ?: "missing"
}
