package com.example.timetable.teacher

import android.util.Base64
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.UUID

/** 作业数据层：手机 / 网页布置的作业经云端加密下发后保存在本机展示。 */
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
                id = map.str("id").ifBlank { UUID.randomUUID().toString() },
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
    private const val DATA_FILE = "homework_data.json"
    private const val IMAGE_DIR = "homework_images"
    private const val MAX_CONTENT = 2000
    private const val MAX_IMAGES = 4
    private const val MAX_IMAGE_BYTES = 5 * 1024 * 1024
    private const val KEEP_DAYS = 30L

    @Synchronized
    fun add(
        day: String,
        subject: String,
        content: String,
        rawImages: List<Any?> = emptyList(),
        source: String = "",
        author: String = "",
    ): Boolean {
        val text = content.trim()
        if (text.length > MAX_CONTENT) return false
        val images = saveImages(UUID.randomUUID().toString().replace("-", ""), rawImages)
        if (text.isBlank() && images.isEmpty()) return false

        val item = HomeworkItem(
            id = "${System.currentTimeMillis()}-${UUID.randomUUID().toString().take(8)}",
            date = day.ifBlank { LocalDate.now().toString() },
            className = DataStore.className(),
            subject = subject.ifBlank { "其他" },
            content = text,
            images = images,
            source = source,
            author = author,
            createdAt = LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")),
        )
        val items = prune(load()).toMutableList()
        items.add(item)
        items.sortBy { "${it.date}|${it.createdAt}" }
        save(items)
        return true
    }

    @Synchronized
    fun todayItems(): List<HomeworkItem> = itemsFor(LocalDate.now().toString())

    @Synchronized
    fun itemsFor(day: String): List<HomeworkItem> = load().filter { it.date == day }

    @Synchronized
    fun recentItems(days: Int = 7): List<HomeworkItem> {
        val cutoff = LocalDate.now().minusDays(days.toLong()).toString()
        return load().filter { it.date >= cutoff }.sortedByDescending { "${it.date}|${it.createdAt}" }
    }

    @Synchronized
    fun snapshotView(): Map<String, Any?> {
        val today = LocalDate.now().toString()
        return linkedMapOf(
            "today" to today,
            "today_items" to itemsFor(today).map { it.toMap() },
        )
    }

    fun imagePath(rel: String): java.io.File? {
        val name = java.io.File(rel).name
        if (name.isBlank()) return null
        val file = java.io.File(DataStore.path(IMAGE_DIR), name)
        return file.takeIf { it.isFile }
    }

    private fun load(): List<HomeworkItem> =
        DataStore.loadMap(DATA_FILE)["items"].asList().mapNotNull { HomeworkItem.from(it) }

    private fun save(items: List<HomeworkItem>) {
        DataStore.save(DATA_FILE, linkedMapOf<String, Any?>("items" to items.map { it.toMap() }))
    }

    private fun prune(items: List<HomeworkItem>): List<HomeworkItem> {
        val cutoff = LocalDate.now().minusDays(KEEP_DAYS).toString()
        val kept = items.filter { it.date >= cutoff }
        val removed = items.filter { it.date < cutoff }.flatMap { it.images }
        removed.forEach { rel -> imagePath(rel)?.runCatching { delete() } }
        return kept
    }

    private fun saveImages(itemId: String, rawImages: List<Any?>): List<String> {
        val dir = DataStore.path(IMAGE_DIR)
        val saved = mutableListOf<String>()
        rawImages.take(MAX_IMAGES).forEachIndexed { index, value ->
            val token = (value as? String).orEmpty()
            val bytes = runCatching { Base64.decode(token, Base64.DEFAULT) }.getOrNull() ?: return@forEachIndexed
            if (bytes.isEmpty() || bytes.size > MAX_IMAGE_BYTES) return@forEachIndexed
            val name = "${itemId}_$index${extension(bytes)}"
            runCatching {
                if (!dir.exists()) dir.mkdirs()
                java.io.File(dir, name).writeBytes(bytes)
            }.onSuccess { saved.add("$IMAGE_DIR/$name") }
        }
        return saved
    }

    private fun extension(bytes: ByteArray): String = when {
        bytes.size >= 8 && bytes[0] == 0x89.toByte() && bytes[1] == 0x50.toByte() -> ".png"
        bytes.size >= 3 && bytes[0] == 0xFF.toByte() && bytes[1] == 0xD8.toByte() -> ".jpg"
        else -> ".png"
    }
}
