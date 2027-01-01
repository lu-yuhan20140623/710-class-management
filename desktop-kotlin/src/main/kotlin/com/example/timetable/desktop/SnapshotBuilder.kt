package com.example.timetable.desktop

/** 数据快照由核心生成（net.lan.snapshot），与手机端 /api/snapshot 完全同源。 */
object SnapshotBuilder {
    fun build(): MutableMap<String, Any?> = NativeCore.call("net.lan.snapshot").asMutableMap()
}
