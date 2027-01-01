package com.example.timetable.teacher

import java.io.File

/** 作业数据层：保存、裁剪、试算与展示都交给 C++ 核心（store.homework.*）。 */
data class HomeworkItem(
    val id: String,
    val date: String,
    val className: String,
    val subject: String,
    val content: String,
    val images: List<String>,
    val source: String,
    val author: String,
    val createdAt: String,
) {
    fun toMap(): MutableMap<String, Any?> = linkedMapOf(
        "id" to id,
        "date" to date,
        "class_name" to className,
        "subject" to subject,
        "content" to content,
        "images" to images,
        "source" to source,
        "author" to author,
        "created_at" to createdAt,
    )

    companion object {
        fun from(raw: Any?): HomeworkItem? {
            val map = raw as? Map<*, *> ?: return null
            val day = map.str("date")
            if (day.isBlank()) return null
            return HomeworkItem(
                id = map.str("id"),
                date = day,
                className = map.str("class_name"),
                subject = map.str("subject").ifBlank { "其他" },
                content = map.str("content"),
                images = map["images"].asList().mapNotNull { it as? String },
                source = map.str("source"),
                author = map.str("author"),
                createdAt = map.str("created_at"),
            )
        }
    }
}

object HomeworkService {
    @Synchronized
    fun add(
        day: String,
        subject: String,
        content: String,
        rawImages: List<Any?> = emptyList(),
        source: String = "",
        author: String = "",
    ): Boolean {
        val result = NativeCore.tryCall(
            "store.homework.add_homework",
            linkedMapOf(
                "day" to day,
                "subject" to subject,
                "content" to content,
                "images" to rawImages,
                "source" to source,
                "author" to author,
            ),
        ).asList()
        return result.getOrNull(0) == true
    }

    @Synchronized
    fun todayItems(): List<HomeworkItem> = items(NativeCore.tryCall("store.homework.today_items"))

    @Synchronized
    fun itemsFor(day: String): List<HomeworkItem> =
        items(NativeCore.tryCall("store.homework.items_for", linkedMapOf("day" to day)))

    @Synchronized
    fun recentItems(days: Int = 7): List<HomeworkItem> =
        items(NativeCore.tryCall("store.homework.recent_items", linkedMapOf("days" to days)))

    @Synchronized
    fun snapshotView(): Map<String, Any?> =
        NativeCore.tryCall("store.homework.snapshot_view").asMap()

    fun imagePath(rel: String): File? {
        val path = NativeCore.tryCall("store.homework.image_path", linkedMapOf("rel" to rel)) as? String
        if (path.isNullOrBlank()) return null
        return File(path).takeIf { it.isFile }
    }

    private fun items(raw: Any?): List<HomeworkItem> =
        raw.asList().mapNotNull { HomeworkItem.from(it) }
}
