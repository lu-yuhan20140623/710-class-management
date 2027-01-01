package com.example.timetable.teacher

import java.util.UUID

/**
 * 局域网只读服务：HTTP 服务端、SSE 推送、配对授权、家长账号登录都由 C++ 核心
 * （net.lan.*）实现，这里只做转发，不再自己起 ServerSocket。
 */
object LanServer {
    private const val STATUS_TTL = 500L

    @Volatile
    private var cachedStatus: Map<String, Any?> = emptyMap()

    @Volatile
    private var cachedAt = 0L

    private fun status(): Map<String, Any?> {
        val now = System.currentTimeMillis()
        if (now - cachedAt > STATUS_TTL) {
            cachedAt = now
            cachedStatus = NativeCore.tryCall("net.lan.status").asMap()
        }
        return cachedStatus
    }

    val running: Boolean
        get() = status()["running"] == true

    val port: Int
        get() = status()["port"].asInt()

    fun start(port: Int = configuredPort()): String? {
        val result = NativeCore.tryCall("net.lan.start", linkedMapOf("port" to port)).asList()
        cachedAt = 0L
        if (result.getOrNull(0) == true) return null
        return result.getOrNull(1)?.toString().orEmpty().ifBlank { "局域网服务启动失败" }
    }

    fun stop() {
        NativeCore.tryCall("net.lan.stop")
        cachedAt = 0L
    }

    fun configuredPort(): Int = NativeCore.tryCall("net.lan.configured_port").asInt(8765)

    fun url(): String = NativeCore.tryCall("net.lan.base_url")?.toString().orEmpty()

    fun lanPcId(): String = NativeCore.tryCall("net.lan.lan_pc_id")?.toString().orEmpty()

    // ---------------- 家长端（局域网只读） ----------------

    fun parentClassId(): String {
        val info = NativeCore.tryCall("net.lan.parent_class_info").asMap()
        val saved = info.str("classId")
        if (saved.isNotBlank()) return saved
        val generated = lanPcId().uppercase()
        saveParentContext(generated, parentAccounts())
        return generated
    }

    fun setParentClassId(value: String) {
        saveParentContext(value.trim().uppercase(), parentAccounts())
    }

    /** 核心没有「读家长账号」的动作，只能读它写下的同一份文件。 */
    fun parentAccounts(): MutableList<Any?> =
        DataStore.loadMap("parent_accounts.json")["accounts"].asMutableList()

    fun addParentAccount(sid: String, studentName: String, key: String): String {
        val studentId = sid.trim()
        val normalized = key.uppercase().filter { it.isLetterOrDigit() }
        if (studentId.isBlank() || normalized.isBlank()) return "学号和密钥不能为空"
        val accounts = parentAccounts()
        accounts.removeAll { it.asMap().str("sid") == studentId }
        accounts.add(linkedMapOf<String, Any?>(
            "accountId" to UUID.randomUUID().toString(),
            "sid" to studentId,
            "studentName" to studentName.trim(),
            // 核心用 SHA-256(归一化后的密钥) 比对，等价于 hash(密钥, 空盐)
            "keyHash" to AuthService.hash(normalized, ""),
        ))
        saveParentContext(parentClassId(), accounts)
        return "家长账号已保存"
    }

    fun removeParentAccount(index: Int): Boolean {
        val accounts = parentAccounts()
        if (index !in accounts.indices) return false
        accounts.removeAt(index)
        saveParentContext(parentClassId(), accounts)
        return true
    }

    private fun saveParentContext(classId: String, accounts: List<Any?>) {
        NativeCore.tryCall(
            "net.lan.set_parent_context",
            linkedMapOf(
                "class_id" to classId,
                "class_name" to DataStore.className(),
                "accounts" to accounts,
            ),
        )
    }

    fun parentStudents(classId: String): List<Map<String, Any?>> =
        NativeCore.tryCall("net.lan.parent_students", linkedMapOf("class_id" to classId))
            .asList().map { it.asMap() }

    fun parentLogin(classId: String, sid: String, key: String): Map<String, Any?> =
        NativeCore.tryCall(
            "net.lan.parent_login",
            linkedMapOf("class_id" to classId, "sid" to sid, "key" to key),
        ).asMap()

    fun parentTokenInfo(token: String): Map<String, Any?>? {
        val info = NativeCore.tryCall("net.lan.parent_token_info", linkedMapOf("token" to token))
        val map = info.asMap()
        return if (map.isEmpty()) null else map
    }

    fun parentSnapshot(sid: String): Map<String, Any?> =
        NativeCore.tryCall("net.lan.parent_snapshot", linkedMapOf("sid" to sid)).asMap()

    // ---------------- 设备授权与配对 ----------------

    fun authorizedDevices(): List<Map<String, Any?>> =
        NativeCore.tryCall("net.lan.authorized_devices").asList().map { it.asMap() }

    fun isAuthorized(deviceId: String): Boolean =
        NativeCore.tryCall("net.lan.is_authorized", linkedMapOf("device_id" to deviceId)) == true

    fun removeDevice(deviceId: String): Boolean =
        NativeCore.tryCall("net.lan.remove_device", linkedMapOf("device_id" to deviceId)) == true

    fun pendingPairs(): List<Map<String, Any?>> =
        NativeCore.tryCall("net.lan.pending_pairs").asList().map { it.asMap() }

    fun pairStatus(id: String): Map<String, Any?> =
        NativeCore.tryCall("net.lan.pair_status", linkedMapOf("id" to id)).asMap()

    fun decidePair(id: String, approve: Boolean): Boolean =
        NativeCore.tryCall("net.lan.decide_pair", linkedMapOf("id" to id, "approve" to approve)) == true

    /** SSE 推送由核心的看护线程负责，宿主无需再广播。 */
    fun publish(event: String, payload: Any?) = Unit

    fun checkAndPublish() {
        cachedAt = 0L
    }
}
