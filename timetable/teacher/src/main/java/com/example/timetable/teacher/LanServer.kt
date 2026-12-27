package com.example.timetable.teacher

import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Collections
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

/** Android 版局域网只读服务，接口与 Python 电脑端一致（含配对授权）。 */
object LanServer {
    private const val DEFAULT_PORT = 8765
    private const val PAIR_TTL = 120_000L
    private const val DEVICES_FILE = "lan_devices.json"
    private const val PARENT_FILE = "parent_accounts.json"
    private const val PARENT_TTL = 12 * 60 * 60 * 1000L
    private var server: ServerSocket? = null
    private val executor = Executors.newCachedThreadPool { r ->
        Thread(r, "lan-teacher").apply { isDaemon = true }
    }
    private val subscribers = Collections.newSetFromMap(ConcurrentHashMap<Socket, Boolean>())
    private val pairs = ConcurrentHashMap<String, MutableMap<String, Any?>>()
    private val parentTokens = ConcurrentHashMap<String, MutableMap<String, Any?>>()
    private var pairSeq = 0
    private var lastFingerprint: Any? = null
    private var lastPushAt = 0L

    @Volatile
    var running: Boolean = false
        private set

    @Volatile
    var port: Int = DEFAULT_PORT
        private set

    fun start(port: Int = configuredPort()): String? = synchronized(this) {
        if (running) return "服务已经在运行"
        val socket = runCatching { ServerSocket(port) }
            .getOrElse { return "端口 $port 启动失败：${it.message}" }
        server = socket
        this.port = port
        running = true
        lastFingerprint = null
        executor.execute {
            while (running) {
                try {
                    val client = socket.accept() ?: break
                    executor.execute { handle(client) }
                } catch (_: Exception) {
                    break
                }
            }
        }
        null
    }

    fun stop() = synchronized(this) {
        running = false
        runCatching { server?.close() }
        server = null
        subscribers.forEach { runCatching { it.close() } }
        subscribers.clear()
    }

    fun configuredPort(): Int {
        val value = DataStore.settings()["lan_port"]?.toString()?.toIntOrNull() ?: return DEFAULT_PORT
        return if (value in 1024..65535) value else DEFAULT_PORT
    }

    fun url(): String = "http://${lanIp()}:$port"

    fun lanPcId(): String {
        val cloud = DataStore.settings()["cloud_api"].asMap().str("device_id")
        return cloud.ifBlank {
            "LAN-" + runCatching { InetAddress.getLocalHost().hostName }.getOrDefault("TEACHER")
        }
    }

    // ---------------- 家长端（局域网只读） ----------------
    private fun parentState(): MutableMap<String, Any?> = DataStore.loadMap(PARENT_FILE)

    fun parentClassId(): String {
        val state = parentState()
        val saved = state.str("classId")
        if (saved.isNotBlank()) return saved
        val generated = lanPcId().uppercase()
        state["classId"] = generated
        state["className"] = DataStore.className()
        DataStore.save(PARENT_FILE, state)
        return generated
    }

    fun setParentClassId(value: String) {
        val state = parentState()
        state["classId"] = value.trim().uppercase()
        state["className"] = DataStore.className()
        DataStore.save(PARENT_FILE, state)
        parentTokens.clear()
    }

    fun parentAccounts(): MutableList<Any?> = parentState()["accounts"].asMutableList()

    private fun normalizeKey(key: String) = key.uppercase().filter { it.isLetterOrDigit() }

    private fun keyHash(normalized: String): String = MessageDigest.getInstance("SHA-256")
        .digest(normalized.toByteArray(StandardCharsets.UTF_8))
        .joinToString("") { "%02x".format(it) }

    fun addParentAccount(sid: String, studentName: String, key: String): String {
        val studentId = sid.trim()
        val normalized = normalizeKey(key)
        if (studentId.isBlank() || normalized.isBlank()) return "学号和密钥不能为空"
        val state = parentState()
        val list = state["accounts"].asMutableList()
        list.removeAll { it.asMap().str("sid") == studentId }
        list.add(linkedMapOf<String, Any?>(
            "accountId" to java.util.UUID.randomUUID().toString(),
            "sid" to studentId,
            "studentName" to studentName.trim(),
            "keyHash" to keyHash(normalized),
        ))
        state["accounts"] = list
        DataStore.save(PARENT_FILE, state)
        return "家长账号已保存"
    }

    fun removeParentAccount(index: Int): Boolean {
        val state = parentState()
        val list = state["accounts"].asMutableList()
        if (index !in list.indices) return false
        list.removeAt(index)
        state["accounts"] = list
        DataStore.save(PARENT_FILE, state)
        return true
    }

    fun parentStudents(classId: String): List<Map<String, Any?>> {
        if (classId.trim().uppercase() != parentClassId()) return emptyList()
        return ScoreService.studentRows(DataStore.className()).map { row ->
            linkedMapOf<String, Any?>("sid" to row.sid, "name" to row.name)
        }
    }

    fun parentLogin(classId: String, sid: String, key: String): Map<String, Any?> {
        if (classId.trim().uppercase() != parentClassId()) {
            return linkedMapOf("ok" to false, "error" to "班级 ID 不正确")
        }
        val normalized = normalizeKey(key)
        if (normalized.isBlank()) return linkedMapOf("ok" to false, "error" to "请输入密钥")
        val account = parentAccounts().firstOrNull { raw ->
            val item = raw.asMap()
            item.str("sid") == sid.trim() && item.str("keyHash") == keyHash(normalized)
        }
        if (account == null) {
            Thread.sleep(150)
            return linkedMapOf("ok" to false, "error" to "学生或密钥不正确")
        }
        val item = account.asMap()
        val token = java.util.UUID.randomUUID().toString().replace("-", "")
        val now = System.currentTimeMillis()
        parentTokens.entries.removeIf { (_, info) -> info.num("expires") < now }
        parentTokens[token] = linkedMapOf<String, Any?>(
            "sid" to item.str("sid"),
            "studentName" to item.str("studentName"),
            "expires" to now + PARENT_TTL,
        )
        return linkedMapOf(
            "ok" to true, "token" to token, "classId" to parentClassId(),
            "className" to DataStore.className(), "sid" to item.str("sid"),
            "studentName" to item.str("studentName"),
        )
    }

    fun parentTokenInfo(token: String): Map<String, Any?>? {
        val info = parentTokens[token.trim()] ?: return null
        if (info.num("expires") < System.currentTimeMillis()) {
            parentTokens.remove(token.trim())
            return null
        }
        return info
    }

    fun parentSnapshot(sid: String): Map<String, Any?> {
        val full = SnapshotBuilder.build()
        val students = full["students"].asList().map { it.asMap() }
        val me = students.firstOrNull { it.str("sid") == sid } ?: emptyMap()
        val name = me.str("name")
        val group = me.str("group")
        val groups = full["groups"].asList().map { it.asMap() }.sortedByDescending { it.num("total") }
        var own: Map<String, Any?> = emptyMap()
        var groupRank = 0
        groups.forEachIndexed { index, item ->
            if (item.str("name") == group) {
                groupRank = index + 1
                own = item
            }
        }
        val groupRows = if (own.isEmpty()) emptyList<Map<String, Any?>>() else listOf(linkedMapOf(
            "name" to own.str("name"), "total" to own.num("total"),
            "rank" to groupRank, "leader" to own.str("leader"),
        ))
        val hygiene = full["hygiene"].asMap()
        val hyRecords = hygiene["records"].asList().map { it.asMap() }.filter { row ->
            row.str("group") == group || (name.isNotBlank() && row.str("member") == name)
        }
        val byReason = linkedMapOf<String, Int>()
        hyRecords.forEach { row ->
            val reason = row.str("reason").ifBlank { "未填写" }
            byReason[reason] = (byReason[reason] ?: 0) + 1
        }
        val hyPairs = hygiene["by_group"].asList().mapNotNull { raw ->
            val pair = raw.asList()
            if (pair.size >= 2) pair[0].toString() to (pair[1].toString().toIntOrNull() ?: 0) else null
        }
        var hyRank = 0
        hyPairs.sortedBy { it.second }.forEachIndexed { index, pair ->
            if (pair.first == group && hyRank == 0) hyRank = index + 1
        }
        val myRecords = own["records"].asList().map { it.asMap() }
            .filter { name.isNotBlank() && it.str("member") == name }.take(60)
        return linkedMapOf(
            "type" to "snapshot", "app" to "class-schedule", "parent_view" to true,
            "version" to full["version"], "class_name" to full["class_name"],
            "server_time" to full["server_time"], "epoch_ms" to full["epoch_ms"],
            "state" to (full["state"] ?: emptyMap<String, Any?>()),
            "reset_hint" to full["reset_hint"],
            "periods" to (full["periods"] ?: emptyList<Any?>()),
            "extra_slots" to (full["extra_slots"] ?: emptyList<Any?>()),
            "schedule" to (full["schedule"] ?: emptyList<Any?>()),
            "extra_schedule" to (full["extra_schedule"] ?: emptyList<Any?>()),
            "student" to linkedMapOf<String, Any?>(
                "sid" to sid, "name" to name, "group" to group,
                "group_rank" to groupRank, "total" to me.num("total"), "records" to myRecords,
            ),
            "groups" to groupRows,
            "group" to own,
            "hygiene" to linkedMapOf<String, Any?>(
                "total_records" to hyRecords.size,
                "total_deduct" to hyRecords.sumOf { kotlin.math.abs(it.num("score").toInt()) },
                "by_group" to hyPairs.filter { it.first == group },
                "group_rank" to hyRank,
                "by_reason" to byReason.entries.sortedByDescending { it.value },
                "records" to hyRecords.take(100),
            ),
            "homework" to emptyMap<String, Any?>(),
        )
    }

    private fun lanIp(): String {
        runCatching {
            NetworkInterface.getNetworkInterfaces().toList().flatMap { it.inetAddresses.toList() }
                .firstOrNull { it is Inet4Address && !it.isLoopbackAddress && it.isSiteLocalAddress }
                ?.hostAddress
                ?.let { return it }
        }
        return runCatching { InetAddress.getByName("127.0.0.1").hostAddress }.getOrDefault("127.0.0.1")
    }

    // ---------------- 设备授权 ----------------
    private fun devices(): MutableMap<String, Any?> = DataStore.loadMap(DEVICES_FILE)

    fun authorizedDevices(): List<Map<String, Any?>> = devices().entries.map { entry ->
        linkedMapOf<String, Any?>("device_id" to entry.key).apply { putAll(entry.value.asMap()) }
    }

    fun isAuthorized(deviceId: String): Boolean {
        val id = deviceId.trim().lowercase()
        return id.isNotBlank() && devices().containsKey(id)
    }

    private fun authorizeDevice(deviceId: String, name: String, ip: String) {
        val id = deviceId.trim().lowercase()
        if (id.isBlank()) return
        synchronized(this) {
            val all = devices()
            val item = all[id].asMutableMap()
            item["name"] = name
            item["ip"] = ip
            item["last_seen"] = java.time.LocalDateTime.now().toString()
            all[id] = item
            DataStore.save(DEVICES_FILE, all)
        }
    }

    fun removeDevice(deviceId: String): Boolean = synchronized(this) {
        val id = deviceId.trim().lowercase()
        val all = devices()
        if (!all.containsKey(id)) return false
        all.remove(id)
        DataStore.save(DEVICES_FILE, all)
        true
    }

    private fun cleanupPairs() {
        val now = System.currentTimeMillis()
        pairs.entries.removeIf { (_, item) -> now - item.num("created") > PAIR_TTL * 5 }
        pairs.values.forEach { item ->
            if (item.str("status") == "pending" && now - item.num("created") > PAIR_TTL) {
                item["status"] = "expired"
            }
        }
    }

    private fun submitPair(deviceId: String, name: String, ip: String): Map<String, Any?> {
        cleanupPairs()
        val id = deviceId.trim().lowercase()
        synchronized(this) {
            pairs.values.firstOrNull { it.str("device_id") == id && it.str("status") == "pending" }
                ?.let { return linkedMapOf("id" to it.str("id"), "status" to "pending") }
            pairSeq++
            val rid = "${System.currentTimeMillis()}-$pairSeq"
            pairs[rid] = linkedMapOf(
                "id" to rid, "device_id" to id, "name" to name, "ip" to ip,
                "created" to System.currentTimeMillis(), "status" to "pending",
            )
            return linkedMapOf("id" to rid, "status" to "pending")
        }
    }

    fun pendingPairs(): List<Map<String, Any?>> {
        cleanupPairs()
        return pairs.values.filter { it.str("status") == "pending" }.map { item ->
            linkedMapOf("id" to item.str("id"), "device_id" to item.str("device_id"),
                "name" to item.str("name"), "ip" to item.str("ip"))
        }
    }

    fun pairStatus(id: String): Map<String, Any?> {
        cleanupPairs()
        val item = pairs[id]
        return linkedMapOf("status" to (item?.str("status") ?: "missing"),
            "device_id" to (item?.str("device_id") ?: ""))
    }

    fun decidePair(id: String, approve: Boolean): Boolean {
        cleanupPairs()
        val item = pairs[id] ?: return false
        if (item.str("status") != "pending") return false
        item["status"] = if (approve) "approved" else "denied"
        if (approve) authorizeDevice(item.str("device_id"), item.str("name"), item.str("ip"))
        return true
    }

    // ---------------- HTTP ----------------
    private fun handle(socket: Socket) {
        try {
            socket.soTimeout = 5000
            val reader = BufferedReader(InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8))
            val request = reader.readLine() ?: return
            val parts = request.split(" ")
            val method = parts.getOrNull(0) ?: "GET"
            val target = parts.getOrNull(1) ?: "/"
            val query = target.substringAfter('?', "")
            val path = target.substringBefore('?')
            val headers = HashMap<String, String>()
            while (true) {
                val line = reader.readLine() ?: break
                if (line.isEmpty()) break
                val index = line.indexOf(':')
                if (index > 0) headers[line.substring(0, index).trim().lowercase()] =
                    line.substring(index + 1).trim()
            }
            val length = headers["content-length"]?.toIntOrNull() ?: 0
            val body = if (length > 0 && length < 1024 * 1024) {
                val chars = CharArray(length)
                var read = 0
                while (read < length) {
                    val n = reader.read(chars, read, length - read)
                    if (n < 0) break
                    read += n
                }
                String(chars, 0, read)
            } else ""

            val deviceId = headers["x-device-id"].orEmpty()
            if (method != "OPTIONS" && path != "/" && path != "/api/ping" &&
                !path.startsWith("/api/pair") && !path.startsWith("/api/parent") && !isAuthorized(deviceId)
            ) {
                sendJson(socket, linkedMapOf(
                    "ok" to false, "error" to "unauthorized",
                    "hint" to "请先在手机端输入电脑 ID 完成配对",
                ), 403)
                return
            }

            when {
                path == "/" -> sendText(socket, "课程表教师端（Android）\n/api/snapshot /api/state /api/schedule /api/scores /api/hygiene /api/events /api/pair /api/parent\n")
                path == "/api/ping" -> sendJson(socket, linkedMapOf(
                    "ok" to true, "app" to "class-schedule", "device" to "android-teacher", "time" to System.currentTimeMillis(),
                ))
                path == "/api/pair" && method == "POST" -> {
                    val payload = runCatching { Json.parse(body).asMap() }.getOrElse { emptyMap() }
                    val pcId = payload.str("pc_id")
                    when {
                        pcId.isBlank() -> sendJson(socket, linkedMapOf("ok" to false, "error" to "请填写电脑 ID"), 400)
                        pcId.lowercase() != lanPcId().lowercase() -> sendJson(socket, linkedMapOf("ok" to false, "error" to "电脑 ID 不正确"), 403)
                        else -> sendJson(socket, submitPair(
                            payload.str("device_id").ifBlank { deviceId },
                            payload.str("name"),
                            socket.inetAddress?.hostAddress.orEmpty(),
                        ))
                    }
                }
                path == "/api/parent/class" -> sendJson(socket, linkedMapOf(
                    "ok" to true, "classId" to parentClassId(), "className" to DataStore.className(),
                ))
                path == "/api/parent/students" -> {
                    val students = parentStudents(param(query, "class_id"))
                    sendJson(socket, linkedMapOf(
                        "ok" to students.isNotEmpty(), "students" to students,
                        "error" to if (students.isEmpty()) "班级 ID 不正确或电脑未设置班级" else "",
                    ))
                }
                path == "/api/parent/snapshot" -> {
                    val info = parentTokenInfo(param(query, "token"))
                    if (info == null) sendJson(socket, linkedMapOf("ok" to false, "error" to "登录已过期，请重新登录"), 401)
                    else sendJson(socket, parentSnapshot(info.str("sid")))
                }
                path == "/api/parent/login" && method == "POST" -> {
                    val payload = runCatching { Json.parse(body).asMap() }.getOrElse { emptyMap() }
                    val result = parentLogin(
                        payload.str("class_id"), payload.str("sid"), payload.str("key"),
                    )
                    sendJson(socket, result, if (result.flag("ok")) 200 else 403)
                }
                path == "/api/pair/status" -> sendJson(socket, pairStatus(param(query, "id")))
                path == "/api/pair/pending" -> sendJson(socket, linkedMapOf("pairs" to pendingPairs()))
                path == "/api/pair/decide" && method == "POST" -> sendJson(socket, linkedMapOf(
                    "ok" to decidePair(param(query, "id"), param(query, "approve") == "1"),
                ))
                path == "/api/pair/devices" -> sendJson(socket, linkedMapOf("devices" to authorizedDevices()))
                path == "/api/pair/device" && method == "DELETE" -> sendJson(socket, linkedMapOf(
                    "ok" to removeDevice(param(query, "id")),
                ))
                path == "/api/snapshot" -> sendJson(socket, SnapshotBuilder.build())
                path == "/api/state" -> sendJson(socket, SnapshotBuilder.build()["state"] ?: emptyMap<String, Any?>())
                path == "/api/schedule" -> {
                    val snap = SnapshotBuilder.build()
                    sendJson(socket, linkedMapOf(
                        "periods" to snap["periods"], "extra_slots" to snap["extra_slots"],
                        "schedule" to snap["schedule"], "extra_schedule" to snap["extra_schedule"],
                    ))
                }
                path == "/api/scores" -> {
                    val snap = SnapshotBuilder.build()
                    sendJson(socket, linkedMapOf("students" to snap["students"], "groups" to snap["groups"]))
                }
                path == "/api/hygiene" -> sendJson(socket, SnapshotBuilder.build()["hygiene"] ?: emptyMap<String, Any?>())
                path == "/api/events" -> sse(socket)
                else -> sendJson(socket, linkedMapOf("error" to "not found"), 404)
            }
        } catch (_: Exception) {
            runCatching { socket.close() }
        }
    }

    private fun param(query: String, key: String): String = query.split('&')
        .firstOrNull { it.startsWith("$key=") }
        ?.substringAfter('=')
        ?.let { runCatching { URLDecoder.decode(it, "UTF-8") }.getOrDefault(it) }
        .orEmpty()

    private fun sendJson(socket: Socket, value: Any?, status: Int = 200) {
        val body = Json.stringify(value).toByteArray(StandardCharsets.UTF_8)
        val header = "HTTP/1.1 $status ${if (status == 200) "OK" else "Error"}\r\nContent-Type: application/json; charset=utf-8\r\n" +
            "Access-Control-Allow-Origin: *\r\nAccess-Control-Allow-Methods: GET, POST, DELETE, OPTIONS\r\n" +
            "Access-Control-Allow-Headers: *\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n"
        socket.getOutputStream().write(header.toByteArray(StandardCharsets.UTF_8) + body)
        socket.getOutputStream().flush()
        socket.close()
    }

    private fun sendText(socket: Socket, text: String) {
        val body = text.toByteArray(StandardCharsets.UTF_8)
        val header = "HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n" +
            "Content-Length: ${body.size}\r\nConnection: close\r\n\r\n"
        socket.getOutputStream().write(header.toByteArray(StandardCharsets.UTF_8) + body)
        socket.getOutputStream().flush()
        socket.close()
    }

    private fun sse(socket: Socket) {
        val out = socket.getOutputStream()
        val header = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n" +
            "Cache-Control: no-cache\r\nAccess-Control-Allow-Origin: *\r\n\r\n"
        out.write(header.toByteArray(StandardCharsets.UTF_8))
        out.write(": connected\n\n".toByteArray(StandardCharsets.UTF_8))
        out.flush()
        subscribers.add(socket)
        var last = System.currentTimeMillis()
        try {
            while (running && socket in subscribers) {
                Thread.sleep(500)
                if (System.currentTimeMillis() - last > 12_000) {
                    out.write(": heartbeat\n\n".toByteArray(StandardCharsets.UTF_8))
                    out.flush()
                    last = System.currentTimeMillis()
                }
            }
        } catch (_: Exception) {
        } finally {
            subscribers.remove(socket)
            runCatching { socket.close() }
        }
    }

    fun publish(event: String, payload: Any?) {
        if (!running) return
        val message = "event: $event\ndata: ${Json.stringify(payload)}\n\n".toByteArray(StandardCharsets.UTF_8)
        subscribers.toList().forEach { socket ->
            try {
                synchronized(socket) {
                    socket.getOutputStream().write(message)
                    socket.getOutputStream().flush()
                }
            } catch (_: Exception) {
                subscribers.remove(socket)
            }
        }
    }

    fun checkAndPublish() {
        if (!running) return
        val key = fingerprint()
        val now = System.currentTimeMillis()
        if (key != lastFingerprint || now - lastPushAt >= 60_000) {
            lastFingerprint = key
            lastPushAt = now
            publish("snapshot", SnapshotBuilder.build())
        }
    }

    private fun fingerprint(): Any {
        val info = ScheduleService.state()
        val stateKey = listOf(
            info.str("state"), info["current_period"], info["next_period"],
            info.flag("is_counting"), info.flag("is_prebell"), info.flag("disabled"),
        )
        val stamps = listOf(
            "class_data.txt", "student_data.txt", "group_data.txt", "hygiene_data.txt",
            "overrides.json", "disabled_ranges.json", "time_blocks.json",
            "settings.json", DEVICES_FILE, PARENT_FILE,
        ).map { name ->
            val file = DataStore.path(name)
            if (file.exists()) listOf(name, file.lastModified(), file.length()) else listOf(name, 0L, 0L)
        }
        return stateKey to stamps
    }
}
