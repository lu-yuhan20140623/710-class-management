package com.example.timetable.teacher

/**
 * 手机端读取的完整数据视图。
 * 结构与 Python 版 /api/snapshot 一致，由 C++ 核心的 net.lan.snapshot 一次性组装。
 */
object SnapshotBuilder {
    fun build(): MutableMap<String, Any?> =
        NativeCore.tryCall("net.lan.snapshot").asMutableMap()
}
