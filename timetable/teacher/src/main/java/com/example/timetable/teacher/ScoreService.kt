package com.example.timetable.teacher

/**
 * 积分数据层：读写、汇总与加分扣分的计算都在 C++ 核心（store.score.*），
 * 这里只保留核心未提供动作的少量结构编辑（增删学生 / 小组、撤销单条记录）。
 */
object ScoreService {
    fun students(): MutableMap<String, Any?> =
        NativeCore.tryCall("store.score.load_students").asMutableMap()

    fun groups(): MutableMap<String, Any?> =
        NativeCore.tryCall("store.score.load_groups").asMutableMap()

    fun classStudents(cls: String): MutableMap<String, Any?> = students()[cls].asMutableMap()

    fun classGroups(cls: String): MutableMap<String, Any?> = groups()[cls].asMutableMap()

    /** 一条记录的分值：扣分取负，字段口径与 Python 版一致。 */
    fun recordDelta(rec: Map<*, *>): Int {
        val score = kotlin.math.abs(rec.num("score"))
        return if (rec.str("operate") == "扣分") -score else score
    }

    fun studentTotal(info: Map<*, *>): Int =
        NativeCore.tryCall("store.score.student_total", linkedMapOf("info" to info)).asInt()

    fun groupOwnRecords(group: Map<*, *>): List<Map<*, *>> =
        NativeCore.tryCall("store.score.group_own_records", linkedMapOf("group" to group))
            .asList().mapNotNull { it as? Map<*, *> }

    fun groupOwnTotal(group: Map<*, *>): Int =
        NativeCore.tryCall("store.score.group_own_total", linkedMapOf("group" to group)).asInt()

    fun groupLegacyTotal(group: Map<*, *>): Int =
        NativeCore.tryCall("store.score.group_legacy_total", linkedMapOf("group" to group)).asInt()

    fun groupTotal(group: Map<*, *>, stu: Map<*, *>): Int = NativeCore.tryCall(
        "store.score.group_total",
        linkedMapOf("group" to group, "stu" to stu),
    ).asInt()

    fun groupOf(groups: Map<*, *>, stu: Map<*, *>): Map<String, String> {
        val result = linkedMapOf<String, String>()
        NativeCore.tryCall(
            "store.score.student_group_map",
            linkedMapOf("groups" to groups, "stu" to stu),
        ).asMap().forEach { (sid, group) -> result[sid] = group?.toString().orEmpty() }
        return result
    }

    fun addPoint(cls: String, sids: List<String>, reason: String, delta: Int): Int {
        if (sids.isEmpty() || delta == 0) return 0
        return NativeCore.tryCall(
            "store.score.add_point_records",
            linkedMapOf("cls" to cls, "sids" to sids, "reason" to reason, "delta" to delta),
        ).asInt()
    }

    fun addGroupPoint(cls: String, groupNames: List<String>, reason: String, delta: Int): Int {
        if (groupNames.isEmpty() || delta == 0) return 0
        return NativeCore.tryCall(
            "store.score.add_group_point_records",
            linkedMapOf("cls" to cls, "gnames" to groupNames, "reason" to reason, "delta" to delta),
        ).asInt()
    }

    fun revokeStudentRecord(cls: String, sid: String, index: Int): Boolean {
        val all = students()
        val stu = all[cls].asMutableMap()
        val info = stu[sid].asMutableMap()
        val records = info["records"].asMutableList()
        if (index !in records.indices) return false
        records.removeAt(index)
        info["records"] = records
        stu[sid] = info
        all[cls] = stu
        val allGroups = groups()
        saveStudents(all)
        syncGroupTotals(all, allGroups)
        return true
    }

    fun syncGroupTotals(allStudents: Map<String, Any?>, allGroups: MutableMap<String, Any?>) {
        NativeCore.tryCall(
            "store.score.sync_group_totals",
            linkedMapOf("students" to allStudents, "groups" to allGroups),
        )
    }

    fun groupRows(cls: String): List<GroupRow> =
        NativeCore.tryCall("store.score.points_group_rows_detail", linkedMapOf("cls" to cls))
            .asList().mapNotNull { raw ->
                // 核心给的是 [组名, 人数, 旧记录分, 本组记录分, 总分]
                val row = raw.asList()
                if (row.size < 5) return@mapNotNull null
                GroupRow(
                    name = row[0].toString(),
                    count = row[1].toString().toIntOrNull() ?: 0,
                    total = row[4].toString().toIntOrNull() ?: 0,
                    own = row[3].toString().toIntOrNull() ?: 0,
                    legacy = row[2].toString().toIntOrNull() ?: 0,
                )
            }.sortedByDescending { it.total }

    fun studentRows(cls: String): List<StudentRow> {
        val leaders = HashSet<String>()
        classGroups(cls).values.forEach { raw ->
            val leader = raw.asMap().str("leader")
            if (leader.isNotBlank()) leaders.add(leader)
        }
        return NativeCore.tryCall("net.lan.roster_rows", linkedMapOf("cls" to cls)).asList()
            .mapNotNull { raw ->
                val item = raw.asMap()
                if (item.isEmpty()) return@mapNotNull null
                val sid = item.str("sid")
                StudentRow(
                    sid = sid,
                    name = item.str("name"),
                    group = item.str("group").ifBlank { "未分组" },
                    total = item.num("total"),
                    isLeader = sid in leaders,
                )
            }
            .sortedWith(compareBy<StudentRow> { it.group }.thenBy { sidKey(it.sid) })
    }

    private fun sidKey(sid: String): String =
        sid.toIntOrNull()?.let { "0${it.toString().padStart(6, '0')}" } ?: "1$sid"

    fun pointRows(cls: String): List<PointRow> {
        val result = mutableListOf<PointRow>()
        val seen = linkedMapOf<String, Int>()
        NativeCore.tryCall("store.score.iter_point_records", linkedMapOf("cls" to cls))
            .asList().forEach { raw ->
                // 核心给的是 [组名, 学号, 姓名, 记录]
                val row = raw.asList()
                if (row.size < 4) return@forEach
                val sid = row[1].toString()
                val rec = row[3].asMap()
                val index = seen.getOrDefault(sid, 0)
                seen[sid] = index + 1
                result.add(
                    PointRow(
                        group = row[0].toString(),
                        sid = sid,
                        name = row[2].toString(),
                        time = rec.str("time"),
                        reason = rec.str("reason"),
                        delta = recordDelta(rec),
                        recordIndex = index,
                    ),
                )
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
        classGroups.values.forEach { raw ->
            val group = raw.asMutableMap()
            val members = group["members"].asMutableList()
            members.removeAll { it?.toString() == sid }
            group["members"] = members
            if (group.str("leader") == sid) group["leader"] = members.firstOrNull()?.toString() ?: ""
        }
        allGroups[cls] = classGroups
        saveStudents(all)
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

    private fun saveStudents(data: Map<String, Any?>) {
        NativeCore.tryCall("store.score.save_students", linkedMapOf("data" to data))
    }

    private fun saveGroups(data: Map<String, Any?>) {
        NativeCore.tryCall("store.score.save_groups", linkedMapOf("data" to data))
    }
}
