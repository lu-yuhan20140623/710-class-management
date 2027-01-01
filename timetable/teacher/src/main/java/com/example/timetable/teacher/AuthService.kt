package com.example.timetable.teacher

import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * 教师密钥：SHA-256(密钥 + salt) 与校验都在 C++ 核心（core.auth.*），
 * 这里只保留「生成随机盐」这件核心没有单独动作的小工具。
 */
object AuthService {
    private val random = SecureRandom()

    fun hash(password: String, salt: String): String =
        NativeCore.tryCall("core.auth._hash", linkedMapOf("password" to password, "salt" to salt))
            ?.toString().orEmpty()

    fun newSalt(): String {
        val bytes = ByteArray(16).also { random.nextBytes(it) }
        return bytes.joinToString("") { "%02x".format(it) }
    }

    fun verify(password: String): Boolean {
        if (password.isEmpty()) return false
        return NativeCore.tryCall("core.auth.verify", linkedMapOf("password" to password)) == true
    }

    fun isDefault(): Boolean = NativeCore.tryCall("core.auth.is_default") == true

    fun change(old: String, new: String): Pair<Boolean, String> {
        val result = NativeCore.tryCall(
            "core.auth.change_password",
            linkedMapOf("old_password" to old, "new_password" to new),
        ).asList()
        return (result.getOrNull(0) == true) to result.getOrNull(1)?.toString().orEmpty()
    }

    fun applyReset(salt: String, hash: String) {
        NativeCore.tryCall(
            "core.auth._write_locked_text",
            linkedMapOf("text" to Json.stringify(linkedMapOf<String, Any?>("salt" to salt, "hash" to hash))),
        )
    }

    fun constantEquals(a: String, b: String): Boolean =
        MessageDigest.isEqual(a.toByteArray(StandardCharsets.UTF_8), b.toByteArray(StandardCharsets.UTF_8))
}

/** roles.json：教师手机号、学生密钥、值日生任命，读写与哈希都在 C++ 核心（core.roles.*）。 */
object RolesService {
    const val KIND_SCORE = "score"
    const val KIND_HYGIENE = "hygiene"

    fun phone(): String =
        NativeCore.tryCall("core.roles.get_phone")?.toString().orEmpty()

    fun verifyPhone(phone: String): Boolean =
        NativeCore.tryCall("core.roles.verify_phone", linkedMapOf("phone" to phone)) == true

    fun setPhone(phone: String): Pair<Boolean, String> {
        val result = NativeCore.tryCall(
            "core.roles.set_phone",
            linkedMapOf("phone" to phone.trim()),
        ).asList()
        return (result.getOrNull(0) == true) to result.getOrNull(1)?.toString().orEmpty()
    }

    fun studentVerify(sid: String, key: String): Boolean {
        if (key.isBlank()) return false
        return NativeCore.tryCall(
            "core.roles.student_verify",
            linkedMapOf("sid" to sid, "key" to key),
        ) == true
    }

    fun studentSetKey(sid: String, newKey: String): Pair<Boolean, String> {
        val result = NativeCore.tryCall(
            "core.roles.student_set_key",
            linkedMapOf("sid" to sid, "new_key" to newKey),
        ).asList()
        return (result.getOrNull(0) == true) to result.getOrNull(1)?.toString().orEmpty()
    }

    fun duties(): List<Map<String, Any?>> =
        NativeCore.tryCall("core.roles.duties").asList().map { it.asMap() }

    fun dutiesFor(sid: String): List<Map<String, Any?>> =
        NativeCore.tryCall("core.roles.duties_for", linkedMapOf("sid" to sid)).asList().map { it.asMap() }

    fun duty(id: String): Map<String, Any?>? {
        val found = NativeCore.tryCall("core.roles.find_duty", linkedMapOf("duty_id" to id))
        val map = found.asMap()
        return if (map.isEmpty()) null else map
    }

    fun dutyVerify(duty: Map<String, Any?>, key: String): Boolean {
        if (key.isBlank()) return false
        return NativeCore.tryCall(
            "core.roles.duty_verify",
            linkedMapOf("duty" to duty, "key" to key),
        ) == true
    }

    fun dutySetKey(id: String, newKey: String): Pair<Boolean, String> {
        val result = NativeCore.tryCall(
            "core.roles.duty_set_key",
            linkedMapOf("duty_id" to id, "new_key" to newKey),
        ).asList()
        return (result.getOrNull(0) == true) to result.getOrNull(1)?.toString().orEmpty()
    }

    fun addDuty(
        sid: String,
        name: String,
        role: String,
        kind: String,
        key: String = "",
    ): Triple<Boolean, String, Map<String, Any?>?> {
        val result = NativeCore.tryCall(
            "core.roles.add_duty",
            linkedMapOf("sid" to sid, "name" to name, "role" to role, "kind" to kind, "key" to key),
        ).asList()
        val duty = result.getOrNull(2).asMap()
        return Triple(result.getOrNull(0) == true, result.getOrNull(1)?.toString().orEmpty(), duty)
    }

    fun removeDuty(id: String): Pair<Boolean, String> {
        val result = NativeCore.tryCall("core.roles.remove_duty", linkedMapOf("duty_id" to id)).asList()
        return (result.getOrNull(0) == true) to result.getOrNull(1)?.toString().orEmpty()
    }

    /** 核心没有「按盐值写回」的动作，重置时直接改 roles.json（与核心同一份文件）。 */
    fun applyStudentReset(sid: String, salt: String, hash: String) {
        val map = DataStore.loadMap("roles.json")
        val students = map["students"].asMutableMap()
        students[sid] = linkedMapOf<String, Any?>("salt" to salt, "hash" to hash)
        map["students"] = students
        DataStore.save("roles.json", map)
    }

    fun applyDutyReset(id: String, salt: String, hash: String) {
        val map = DataStore.loadMap("roles.json")
        val list = map["duties"].asMutableList()
        for (i in list.indices) {
            val duty = list[i].asMutableMap()
            if (duty.str("id") != id) continue
            duty["salt"] = salt
            duty["hash"] = hash
            list[i] = duty
            break
        }
        map["duties"] = list
        DataStore.save("roles.json", map)
    }
}

/** 手机确认后生效的密钥重置请求；审批队列在 C++ 核心（net.lan.*approval*）。 */
object KeyResetService {
    fun submit(kind: String, target: String, title: String, detail: String, newKey: String): Pair<Boolean, String> {
        val salt = AuthService.newSalt()
        val hash = AuthService.hash(newKey, salt)
        val id = Approvals.submit("reset", title, detail).str("id")
        if (id.isBlank()) return false to "提交审批失败"
        val pending = DataStore.loadMap("pending_resets.json")
        pending[id] = linkedMapOf<String, Any?>(
            "kind" to kind, "target" to target, "salt" to salt, "hash" to hash,
        )
        DataStore.save("pending_resets.json", pending)
        return true to id
    }

    fun status(id: String): String = Approvals.status(id)

    fun apply(id: String): Pair<Boolean, String> {
        if (Approvals.status(id) != "approved") return false to "手机尚未确认"
        val pending = DataStore.loadMap("pending_resets.json")
        val item = pending[id].asMap()
        if (item.isEmpty()) return false to "重置请求已失效"
        when (item.str("kind")) {
            "teacher" -> AuthService.applyReset(item.str("salt"), item.str("hash"))
            "student" -> RolesService.applyStudentReset(item.str("target"), item.str("salt"), item.str("hash"))
            "duty" -> RolesService.applyDutyReset(item.str("target"), item.str("salt"), item.str("hash"))
            else -> return false to "未知的重置类型"
        }
        pending.remove(id)
        DataStore.save("pending_resets.json", pending)
        return true to "密钥已重置"
    }
}
