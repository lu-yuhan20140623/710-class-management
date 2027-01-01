package com.example.timetable.desktop

/**
 * 积分数据层：文件读写与统计全部由核心完成（store.score.*），
 * 这里只做界面行模型（GroupRow / StudentRow / PointRow）的转换。
 */
object ScoreService {
    fun students(): MutableMap<String, Any?> = NativeCore.call("store.score.load_students").asMutableMap()

    fun groups(): MutableMap<String, Any?> = NativeCore.call("store.score.load_groups").asMutableMap()

    fun classStudents(cls: String): MutableMap<String, Any?> = students()[cls].asMutableMap()

    fun classGroups(cls: String): MutableMap<String, Any?> = groups()[cls].asMutableMap()

    fun recordDelta(rec: Map<*, *>): Int {
        val score = kotlin.math.abs(rec.num("score"))
        return if (rec.str("operate") == "扣分") -score else score
    }

    fun studentTotal(info: Map<*, *>): Int = count("store.score.student_total", linkedMapOf("info" to info))

    fun groupOwnRecords(group: Map<*, *>): List<Map<*, *>> =
        NativeCore.call("store.score.group_own_records", linkedMapOf("group" to group))
            .asList().mapNotNull { it as? Map<*, *> }

    fun groupOwnTotal(group: Map<*, *>): Int = count("store.score.group_own_total", linkedMapOf("group" to group))

    fun groupLegacyTotal(group: Map<*, *>): Int =
        count("store.score.group_legacy_total", linkedMapOf("group" to group))

    fun groupTotal(group: Map<*, *>, stu: Map<*, *>): Int =
        count("store.score.group_total", linkedMapOf("group" to group, "stu" to stu))

    fun groupOf(groups: Map<*, *>, stu: Map<*, *>): Map<String, String> =
        NativeCore.call("store.score.student_group_map", linkedMapOf("groups" to groups, "stu" to stu))
            .asMap().mapValues { (_, value) -> value?.toString().orEmpty() }

    fun addPoint(cls: String, sids: List<String>, reason: String, delta: Int): Int = count(
        "store.score.add_point_records",
        linkedMapOf("cls" to cls, "sids" to sids, "reason" to reason, "delta" to delta),
    )

    fun addGroupPoint(cls: String, groupNames: List<String>, reason: String, delta: Int): Int = count(
        "store.score.add_group_point_records",
        linkedMapOf("cls" to cls, "gnames" to groupNames, "reason" to reason, "delta" to delta),
    )

    fun revokeStudentRecord(cls: String, sid: String, index: Int): Boolean {
        val all = students()
        val stu = all[cls].asMutableMap()
        val info = stu[sid].asMutableMap()
        val records = info["records"].asMutableList()
        if (index !in records.indices) return false
        records.removeAt(index)
        info["records"] = records
        info["total_score"] = studentTotal(info)
        stu[sid] = info
        all[cls] = stu
        saveStudents(all)
        syncGroupTotals(all, groups())
        return true
    }

    /** 小组总分统一由核心重算；传入的 groups 只作数据源，重算结果由核心落盘。 */
    fun syncGroupTotals(allStudents: Map<String, Any?>, allGroups: MutableMap<String, Any?>) {
        NativeCore.call(
            "store.score.sync_group_totals",
            linkedMapOf("students" to allStudents, "groups" to allGroups),
        )
    }

    fun groupRows(cls: String): List<GroupRow> =
        NativeCore.call("store.score.points_group_rows_detail", linkedMapOf("cls" to cls))
            .asList().mapNotNull { raw ->
                val cells = raw.asList()
                if (cells.size < 5) return@mapNotNull null
                GroupRow(
                    name = cells[0]?.toString().orEmpty(),
                    count = cells[1].toIntOrZero(),
                    total = cells[4].toIntOrZero(),
                    own = cells[3].toIntOrZero(),
                    legacy = cells[2].toIntOrZero(),
                )
            }

    fun studentRows(cls: String): List<StudentRow> {
        val stu = classStudents(cls)
        val classes = classGroups(cls)
        val groupOf = groupOf(classes, stu)
        val leaders = classes.values.mapNotNull { it.asMap()["leader"]?.toString() }.toSet()
        return stu.map { (sid, value) ->
            val info = value.asMap()
            StudentRow(
                sid = sid,
                name = info.str("name"),
                group = groupOf[sid] ?: "未分组",
                total = studentTotal(info),
                isLeader = sid in leaders,
            )
        }.sortedWith(compareBy<StudentRow> { it.group }.thenBy { sidKey(it.sid) })
    }

    private fun sidKey(sid: String): String =
        sid.toIntOrNull()?.let { "0${it.toString().padStart(6, '0')}" } ?: "1$sid"

    fun pointRows(cls: String): List<PointRow> {
        val stu = classStudents(cls)
        val groupOf = groupOf(classGroups(cls), stu)
        val result = mutableListOf<PointRow>()
        stu.forEach { (sid, value) ->
            val info = value.asMap()
            info["records"].asList().forEachIndexed { index, raw ->
                val rec = raw.asMap()
                result.add(
                    PointRow(
                        group = groupOf[sid] ?: "未分组",
                        sid = sid,
                        name = info.str("name"),
                        time = rec.str("time"),
                        reason = rec.str("reason"),
                        delta = recordDelta(rec),
                        recordIndex = index,
                    ),
                )
            }
        }
        return result.sortedByDescending { it.time }
    }

    fun addStudent(cls: String, sid: String, name: String): String? {
        if (sid.isBlank() || name.isBlank()) return "学号与姓名不能为空"
        val all = students()
        val stu = all[cls].asMutableMap()
        if (stu.containsKey(sid)) return "学号已存在"
        stu[sid] = linkedMapOf<String, Any?>(
            "stu_id" to sid,
            "name" to name,
            "records" to mutableListOf<Any?>(),
            "total_score" to 0,
        )
        all[cls] = stu
        saveStudents(all)
        return null
    }

    fun removeStudent(cls: String, sid: String) {
        val all = students()
        val stu = all[cls].asMutableMap()
        stu.remove(sid)
        all[cls] = stu
        val allGroups = groups()
        val classGroups = allGroups[cls].asMutableMap()
        classGroups.values.forEach { value ->
            val group = value.asMutableMap()
            val members = group["members"].asMutableList()
            members.removeAll { it?.toString() == sid }
            group["members"] = members
            if (group.str("leader") == sid) group["leader"] = members.firstOrNull()?.toString() ?: ""
        }
        allGroups[cls] = classGroups
        saveStudents(all)
        saveGroups(allGroups)
        syncGroupTotals(all, allGroups)
    }

    fun addGroup(cls: String, name: String): String? {
        if (name.isBlank()) return "小组名不能为空"
        val all = groups()
        val classGroups = all[cls].asMutableMap()
        if (classGroups.containsKey(name)) return "小组已存在"
        classGroups[name] = linkedMapOf<String, Any?>(
            "leader" to "",
            "members" to mutableListOf<Any?>(),
            "total_score" to 0,
            "record" to mutableListOf<Any?>(),
        )
        all[cls] = classGroups
        saveGroups(all)
        return null
    }

    fun deleteGroup(cls: String, name: String) {
        val all = groups()
        val classGroups = all[cls].asMutableMap()
        classGroups.remove(name)
        all[cls] = classGroups
        saveGroups(all)
    }

    fun setGroupMembers(cls: String, name: String, members: List<String>, leader: String) {
        val all = groups()
        val classGroups = all[cls].asMutableMap()
        val group = classGroups[name].asMutableMap()
        group["members"] = members.toMutableList<Any?>()
        group["leader"] = leader
        classGroups[name] = group
        all[cls] = classGroups
        saveGroups(all)
        syncGroupTotals(students(), all)
    }

    private fun saveStudents(all: Map<String, Any?>) =
        NativeCore.call("store.score.save_students", linkedMapOf("data" to all))

    private fun saveGroups(all: Map<String, Any?>) =
        NativeCore.call("store.score.save_groups", linkedMapOf("data" to all))

    private fun count(action: String, args: Map<String, Any?> = emptyMap()): Int =
        (NativeCore.call(action, args) as? Number)?.toInt() ?: 0

    private fun Any?.toIntOrZero(): Int = (this as? Number)?.toInt() ?: 0
}
