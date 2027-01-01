package com.example.timetable.desktop

import java.time.LocalDateTime
import java.time.LocalTime

/**
 * 课表、调课、禁用时间段与当前课节状态。
 * 全部读写与判定都由核心提供（store.schedule.*），这里只保留界面需要的节次视图与文案。
 */
object ScheduleService {
    val weekdayNames = listOf("星期一", "星期二", "星期三", "星期四", "星期五")

    private const val PRACTICE_ID = 99
    private const val EVENING_ID = 100
    private val periodName = Regex("^第\\d+节$")
    private val practiceFallback = Period(PRACTICE_ID, "午间小练", LocalTime.of(12, 25), LocalTime.of(12, 50))
    private val eveningFallback = Period(EVENING_ID, "晚辅", LocalTime.of(17, 10), LocalTime.of(18, 10))

    private class Block(val id: Int, val name: String, val start: LocalTime, val end: LocalTime)

    /** 核心时间块与界面节次编号的对照表：界面沿用 1..7 的连续编号，核心用 1..9（含小练、晚辅）。 */
    private class Layout(
        val periods: List<Period>,
        val practice: Period,
        val evening: Period,
        val periodBlocks: Map<Int, Int>,
        val practiceBlock: Int,
        val eveningBlock: Int,
        val schedule: Map<Int, Map<Int, String>>,
    )

    private val layout: Layout by lazy { loadLayout() }

    val periods: List<Period> get() = layout.periods

    val practice: Period get() = layout.practice

    val evening: Period get() = layout.evening

    val extraSlots: List<Period> get() = listOf(layout.practice, layout.evening)

    /** 午间小练每天科目。 */
    val practiceSubjects: Map<Int, String> by lazy {
        (0 until 5).associateWith { subjectOfBlock(it, layout.practiceBlock) }
    }

    /** 核心配置里的默认课表（不含调课），键为界面节次编号。 */
    val defaultSchedule: Map<Int, Map<Int, String>> get() = layout.schedule

    private fun loadLayout(): Layout {
        val config = NativeCore.call("store.schedule.config").asMap()
        val blocks = config["blocks"].asList().mapNotNull { raw ->
            val item = raw.asMap()
            val id = (item["id"] as? Number)?.toInt() ?: return@mapNotNull null
            val start = parseClock(item.str("start")) ?: return@mapNotNull null
            val end = parseClock(item.str("end")) ?: return@mapNotNull null
            Block(id, item.str("name").ifBlank { "第${id}节" }, start, end)
        }.sortedBy { it.start }

        val practice = blocks.firstOrNull { it.name.contains("练") }
            ?: blocks.firstOrNull { !periodName.matches(it.name) }
        val evening = blocks.lastOrNull { it.name.contains("晚") && it !== practice }
            ?: blocks.lastOrNull { it !== practice && !periodName.matches(it.name) }

        val periodBlocks = linkedMapOf<Int, Int>()
        val periods = mutableListOf<Period>()
        blocks.forEach { block ->
            if (block === practice || block === evening) return@forEach
            val index = periods.size + 1
            periods.add(Period(index, block.name, block.start, block.end))
            periodBlocks[index] = block.id
        }

        val indexOfBlock = periodBlocks.entries.associate { (index, blockId) -> blockId to index }
        val schedule = config["schedule"].asMap().entries.mapNotNull { entry ->
            val day = entry.key.toIntOrNull() ?: return@mapNotNull null
            val cells = entry.value.asMap().entries.mapNotNull { cell ->
                val index = indexOfBlock[cell.key.toIntOrNull() ?: return@mapNotNull null]
                    ?: return@mapNotNull null
                index to cell.value.toString()
            }.toMap()
            day to cells
        }.toMap()

        return Layout(
            periods = periods,
            practice = practice?.let { Period(PRACTICE_ID, it.name, it.start, it.end) } ?: practiceFallback,
            evening = evening?.let { Period(EVENING_ID, it.name, it.start, it.end) } ?: eveningFallback,
            periodBlocks = periodBlocks,
            practiceBlock = practice?.id ?: -1,
            eveningBlock = evening?.id ?: -1,
            schedule = schedule,
        )
    }

    fun overrides(): MutableMap<String, Any?> =
        NativeCore.call("store.schedule.get_all_overrides").asMutableMap()

    fun subject(day: Int, period: Int): String = subjectOfBlock(day, layout.periodBlocks[period] ?: -1)

    private fun subjectOfBlock(day: Int, blockId: Int): String {
        if (day < 0 || blockId < 0) return ""
        return NativeCore.call(
            "store.schedule.get_subject",
            linkedMapOf("day" to day, "period" to blockId),
        )?.toString().orEmpty()
    }

    fun setOverride(day: Int, period: Int, subject: String) {
        val blockId = layout.periodBlocks[period] ?: return
        NativeCore.call(
            "store.schedule.set_override",
            linkedMapOf("day" to day, "period" to blockId, "subject" to subject),
        )
    }

    fun clearOverrides() {
        overrides().keys.forEach { key ->
            val parts = key.split('-')
            val day = parts.getOrNull(0)?.toIntOrNull() ?: return@forEach
            val blockId = parts.getOrNull(1)?.toIntOrNull() ?: return@forEach
            NativeCore.call(
                "store.schedule.set_override",
                linkedMapOf("day" to day, "period" to blockId, "subject" to ""),
            )
        }
    }

    fun disabledRanges(): MutableList<MutableMap<String, Any?>> =
        NativeCore.call("store.schedule.get_all_disabled_ranges").asList().mapNotNull { raw ->
            val item = raw.asMap()
            val start = parseDateTime(item.str("start")) ?: return@mapNotNull null
            val end = parseDateTime(item.str("end")) ?: return@mapNotNull null
            if (!end.isAfter(start)) return@mapNotNull null
            linkedMapOf<String, Any?>("start" to start, "end" to end, "note" to item.str("note"))
        }.toMutableList()

    fun addDisabled(start: LocalDateTime, end: LocalDateTime, note: String): Boolean {
        if (!end.isAfter(start)) return false
        return NativeCore.call(
            "store.schedule.add_disabled_range",
            linkedMapOf(
                "start" to start.format(DATE_TIME),
                "end" to end.format(DATE_TIME),
                "note" to note,
            ),
        ) == true
    }

    fun removeDisabled(index: Int): Boolean =
        NativeCore.call("store.schedule.remove_disabled_range", linkedMapOf("index" to index)) == true

    fun disabledNow(now: LocalDateTime = LocalDateTime.now()): Pair<Boolean, String> {
        val result = NativeCore.call(
            "store.schedule.is_in_disabled_period",
            linkedMapOf("dt" to now.format(DATE_TIME)),
        ).asList()
        val disabled = result.getOrNull(0) == true
        val note = result.getOrNull(1)?.toString().orEmpty()
        return disabled to if (disabled) note.ifBlank { "禁用中" } else ""
    }

    fun slots(day: Int): List<Slot> =
        NativeCore.call("store.schedule.day_slots", linkedMapOf("day" to day)).asList().mapNotNull { raw ->
            val item = raw.asMap()
            val start = parseClock(item.str("start")) ?: return@mapNotNull null
            val end = parseClock(item.str("end")) ?: return@mapNotNull null
            Slot(
                key = (item["key"] as? Number)?.toInt() ?: 0,
                name = item.str("name"),
                subject = item.str("subject"),
                start = start,
                end = end,
                kind = item.str("kind", "period"),
            )
        }.sortedBy { it.start }

    fun state(now: LocalDateTime = LocalDateTime.now()): MutableMap<String, Any?> {
        val info = NativeCore.call(
            "store.schedule.find_current_period",
            linkedMapOf("dt" to now.format(DATE_TIME)),
        ).asMutableMap()
        // 核心在部分状态下返回完整时间戳，统一成 HH:mm，界面显示保持不变
        listOf("current_start", "current_end", "next_start", "next_end").forEach { key ->
            shortenClock(info, key)
        }
        if (info.flag("disabled") && info.str("disabled_note").isBlank()) info["disabled_note"] = "禁用中"
        return info
    }

    private fun shortenClock(info: MutableMap<String, Any?>, key: String) {
        val text = info[key] as? String ?: return
        if (text.length <= 5 || ' ' !in text) return
        val time = runCatching { LocalDateTime.parse(text, DATE_TIME).toLocalTime() }.getOrNull() ?: return
        info[key] = time.format(HH_MM)
    }

    fun stateLine(info: Map<*, *>): String = when (info.str("state")) {
        "in_class" -> "正在上课 · ${info.str("current_name")} ${info.str("current_subject")}"
        "before_class" -> "上课前 · 下一节 ${info.str("next_subject")}"
        "between_class" -> "课间 · 下一节 ${info.str("next_subject")}"
        "after_school" -> "已放学"
        "weekend" -> "周末"
        "disabled" -> "暂停提醒 · ${info.str("disabled_note")}"
        else -> "等待状态更新"
    }

    private fun parseClock(text: String): LocalTime? =
        runCatching { LocalTime.parse(text, HH_MM) }.recoverCatching { LocalTime.parse(text) }.getOrNull()

    private fun parseDateTime(text: String): LocalDateTime? = runCatching {
        LocalDateTime.parse(text, DATE_TIME)
    }.recoverCatching {
        LocalDateTime.parse(text.replace('T', ' '), DATE_TIME)
    }.recoverCatching {
        LocalDateTime.parse(text.replace(' ', 'T'), MINUTE_FORMAT)
    }.getOrNull()
}
