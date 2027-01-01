package com.example.timetable.teacher

import java.time.LocalDateTime
import java.time.LocalTime

/**
 * 课表、调课、禁用时间段与当前课节。
 * 数据与判定逻辑都在 C++ 核心（store.schedule.*），这里只做 JSON ↔ Kotlin 的类型转换。
 */
object ScheduleService {
    val weekdayNames = listOf("星期一", "星期二", "星期三", "星期四", "星期五")

    /** 核心返回的生效配置：{"blocks":[...],"schedule":{星期: {时间块: 科目}}}。 */
    fun config(): Map<String, Any?> = NativeCore.tryCall("store.schedule.config").asMap()

    private fun periodsOf(config: Map<String, Any?>): List<Period> =
        config["blocks"].asList().mapNotNull { raw ->
            val item = raw.asMap()
            val id = item.num("id")
            val name = item.str("name")
            val start = runCatching { LocalTime.parse(item.str("start"), HH_MM) }.getOrNull()
            val end = runCatching { LocalTime.parse(item.str("end"), HH_MM) }.getOrNull()
            if (id <= 0 || name.isBlank() || start == null || end == null) null
            else Period(id, name, start, end)
        }.sortedBy { it.start }

    fun blocks(): List<Period> = periodsOf(config())

    fun saveBlocks(list: List<Period>) {
        val schedule = config()["schedule"] ?: linkedMapOf<String, Any?>()
        val blocks = list.map { block ->
            linkedMapOf<String, Any?>(
                "id" to block.id,
                "name" to block.name,
                "start" to block.start.format(HH_MM),
                "end" to block.end.format(HH_MM),
            )
        }
        NativeCore.tryCall(
            "store.schedule.save_config",
            linkedMapOf("blocks" to blocks, "schedule" to schedule),
        )
    }

    fun resetBlocks() {
        NativeCore.tryCall("store.schedule.reset_config")
    }

    fun nextBlockId(): Int = (blocks().maxOfOrNull { it.id } ?: 0) + 1

    fun subjectOptions(): List<String> {
        val options = linkedSetOf<String>()
        config()["schedule"].asMap().values.forEach { row ->
            row.asMap().values.forEach { value -> options.add(value.toString()) }
        }
        blocks().forEach { options.add(it.name) }
        overrides().values.forEach { options.add(it.toString()) }
        return options.filter { it.isNotBlank() }.sorted()
    }

    fun overrides(): MutableMap<String, Any?> =
        NativeCore.tryCall("store.schedule.get_all_overrides").asMutableMap()

    fun subject(day: Int, period: Int): String {
        val value = NativeCore.tryCall(
            "store.schedule.get_subject",
            linkedMapOf("day" to day, "period" to period),
        )?.toString().orEmpty()
        if (value.isNotBlank()) return value
        // 新增的时间块还没排课：沿用块名，保持界面不出现空白格里没字
        return blocks().firstOrNull { it.id == period }?.name.orEmpty()
    }

    fun setOverride(day: Int, period: Int, subject: String) {
        NativeCore.tryCall(
            "store.schedule.set_override",
            linkedMapOf("day" to day, "period" to period, "subject" to subject),
        )
    }

    fun clearOverrides() {
        overrides().keys.forEach { key ->
            val day = key.substringBefore('-').toIntOrNull() ?: return@forEach
            val period = key.substringAfter('-').toIntOrNull() ?: return@forEach
            NativeCore.tryCall(
                "store.schedule.set_override",
                linkedMapOf("day" to day, "period" to period, "subject" to ""),
            )
        }
    }

    fun disabledRanges(): MutableList<MutableMap<String, Any?>> {
        val result = mutableListOf<MutableMap<String, Any?>>()
        NativeCore.tryCall("store.schedule.get_all_disabled_ranges").asList().forEach { raw ->
            val item = raw.asMap()
            val start = runCatching { LocalDateTime.parse(item.str("start"), DATE_TIME) }.getOrNull()
            val end = runCatching { LocalDateTime.parse(item.str("end"), DATE_TIME) }.getOrNull()
            if (start != null && end != null && end.isAfter(start)) {
                result.add(linkedMapOf("start" to start, "end" to end, "note" to item.str("note")))
            }
        }
        return result.sortedBy { it["start"] as LocalDateTime }.toMutableList()
    }

    fun addDisabled(start: LocalDateTime, end: LocalDateTime, note: String): Boolean {
        if (!end.isAfter(start)) return false
        val ok = NativeCore.tryCall(
            "store.schedule.add_disabled_range",
            linkedMapOf(
                "start" to start.format(MINUTE_FORMAT),
                "end" to end.format(MINUTE_FORMAT),
                "note" to note,
            ),
        )
        return ok == true
    }

    fun removeDisabled(index: Int): Boolean =
        NativeCore.tryCall("store.schedule.remove_disabled_range", linkedMapOf("index" to index)) == true

    fun disabledNow(now: LocalDateTime = LocalDateTime.now()): Pair<Boolean, String> {
        val result = NativeCore.tryCall(
            "store.schedule.is_in_disabled_period",
            linkedMapOf("now" to now.format(DATE_TIME)),
        ).asList()
        val disabled = result.getOrNull(0) == true
        return disabled to result.getOrNull(1)?.toString().orEmpty()
    }

    fun slots(day: Int): List<Slot> =
        NativeCore.tryCall("store.schedule.day_slots", linkedMapOf("day" to day)).asList().mapNotNull { raw ->
            val item = raw.asMap()
            val start = runCatching { LocalTime.parse(item.str("start"), HH_MM) }.getOrNull()
            val end = runCatching { LocalTime.parse(item.str("end"), HH_MM) }.getOrNull()
            if (start == null || end == null) null
            else Slot(item.num("key"), item.str("name"), item.str("subject"), start, end, item.str("kind"))
        }.sortedBy { it.start }

    fun state(now: LocalDateTime = LocalDateTime.now()): MutableMap<String, Any?> {
        val info = NativeCore.tryCall(
            "store.schedule.find_current_period",
            linkedMapOf("dt" to now.format(DATE_TIME)),
        ).asMutableMap()
        if (info.isEmpty()) {
            return linkedMapOf(
                "state" to "after_school", "day" to -1, "current_period" to null,
                "current_name" to "", "current_subject" to "", "current_start" to null,
                "current_end" to null, "next_period" to null, "next_name" to "",
                "next_subject" to "", "next_start" to null, "next_end" to null,
                "seconds_to_next" to 0, "is_counting" to false, "is_prebell" to false,
                "seconds_to_prebell" to 0, "disabled" to false, "disabled_note" to "",
                "school_end" to "",
            )
        }
        // 核心给的是完整时间戳，界面只显示 HH:MM
        listOf("next_start", "next_end").forEach { key ->
            val text = info[key]?.toString().orEmpty()
            if (text.length >= 16 && text.contains(' ')) info[key] = text.substring(11, 16)
        }
        return info
    }

    fun stateLine(info: Map<*, *>): String {
        val next = info.str("next_subject").ifBlank { info.str("next_name") }
        val beforeLine = when {
            info.flag("is_prebell") -> "预备铃中 · 下一节 $next"
            info.flag("is_counting") -> "倒计时 ${info.num("seconds_to_prebell").toInt().coerceAtLeast(0)} 秒 · 下一节 $next"
            else -> "上课前 · 下一节 $next"
        }
        return when (info.str("state")) {
            "in_class" -> "正在上课 · ${info.str("current_name")} ${info.str("current_subject")}"
            "before_class" -> beforeLine
            "between_class" -> if (info.flag("is_prebell") || info.flag("is_counting")) beforeLine else "课间 · 下一节 $next"
            "after_school" -> "已放学"
            "weekend" -> "周末"
            "disabled" -> "暂停提醒 · ${info.str("disabled_note")}"
            else -> "等待状态更新"
        }
    }
}
