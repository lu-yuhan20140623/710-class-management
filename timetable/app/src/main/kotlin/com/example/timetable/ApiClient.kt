package com.example.timetable

import android.content.Context
import android.os.Handler
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject
import java.math.BigInteger
import java.net.HttpURLConnection
import java.net.URL

/** 已绑定的一台电脑：id 是电脑端设备 ID，pub 是电脑端公钥。 */
data class BoundPc(val id: String, val name: String, val pub: String)

/** 官网后端的本地存储：设备身份、服务器地址、已绑定电脑列表。 */
object ApiStore {
    const val DEFAULT_BASE = "https://20261120-class-management.top"
    /** 主域不可达或 5xx 时自动切到兜底域。 */
    const val BASE_FALLBACK = "https://710-class-management.pages.dev"
    // 旧默认站点：老配置自动迁到新主域（710 域保留为兜底）
    private val LEGACY_BASES = setOf(
        "https://classmanagement.de5.net",
        "https://710-class-management.pages.dev",
    )
    private const val PREFS = "lan_config"

    /** 当前实际生效的域名；空表示用设置里的主域。 */
    @Volatile
    private var activeBase = ""
    private var primaryRetryAt = 0L

    private fun prefs(ctx: Context) =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun base(ctx: Context): String {
        val stored = (prefs(ctx).getString("api_base", "") ?: "").trim().trimEnd('/')
        if (stored.isBlank() || stored in LEGACY_BASES) return DEFAULT_BASE
        return stored
    }

    /** 请求地址：已降级时优先兜底域，5 分钟后再回头试主域。 */
    fun bases(ctx: Context): List<String> {
        val primary = base(ctx)
        if (activeBase.isNotBlank() && activeBase != primary &&
            System.currentTimeMillis() >= primaryRetryAt
        ) {
            activeBase = ""
        }
        val first = activeBase.ifBlank { primary }
        if (first != primary) return listOf(first)
        return listOf(primary, BASE_FALLBACK).distinct()
    }

    fun markBase(value: String) {
        activeBase = value.trimEnd('/')
        primaryRetryAt = if (activeBase == DEFAULT_BASE) 0L
        else System.currentTimeMillis() + 300_000L
    }

    /** 当前可用的云端地址（事件流、更新检查用）。 */
    fun effective(ctx: Context): String = activeBase.ifBlank { base(ctx) }

    fun setBase(ctx: Context, value: String) {
        prefs(ctx).edit().putString("api_base", value.trim().trimEnd('/')).apply()
    }

    fun deviceId(ctx: Context): String =
        prefs(ctx).getString("api_device_id", "") ?: ""

    fun secret(ctx: Context): String =
        prefs(ctx).getString("api_secret", "") ?: ""

    fun saveDevice(ctx: Context, id: String, secret: String) {
        prefs(ctx).edit().putString("api_device_id", id)
            .putString("api_secret", secret).apply()
    }

    fun clearDevice(ctx: Context) {
        prefs(ctx).edit().remove("api_device_id").remove("api_secret").apply()
    }

    /** 手机端私钥：App 重启后不变，已派生的会话密钥继续可用。 */
    fun priv(ctx: Context): BigInteger {
        val stored = prefs(ctx).getString("api_priv", "") ?: ""
        if (stored.length >= 32) {
            try {
                return BigInteger(stored, 16)
            } catch (_: Exception) {
            }
        }
        return RelayCrypto.randomPrivate().also {
            prefs(ctx).edit().putString("api_priv", it.toString(16)).apply()
        }
    }

    fun pcs(ctx: Context): List<BoundPc> {
        val raw = prefs(ctx).getString("api_pcs", "[]") ?: "[]"
        return try {
            val arr = JSONArray(raw)
            (0 until arr.length()).mapNotNull { i ->
                val o = arr.optJSONObject(i) ?: return@mapNotNull null
                val id = o.optString("id")
                if (id.isBlank()) null
                else BoundPc(id, o.optString("name"), o.optString("pub"))
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun savePcs(ctx: Context, list: List<BoundPc>) {
        val arr = JSONArray()
        list.forEach {
            arr.put(JSONObject().put("id", it.id).put("name", it.name).put("pub", it.pub))
        }
        prefs(ctx).edit().putString("api_pcs", arr.toString()).apply()
    }

    fun upsertPc(ctx: Context, pc: BoundPc) {
        val list = pcs(ctx).filterNot { it.id == pc.id } + pc
        savePcs(ctx, list)
    }

    fun removePc(ctx: Context, id: String) {
        savePcs(ctx, pcs(ctx).filterNot { it.id == id })
        if (activeId(ctx) == id) setActive(ctx, pcs(ctx).firstOrNull()?.id ?: "")
    }

    fun find(ctx: Context, id: String): BoundPc? = pcs(ctx).firstOrNull { it.id == id }

    fun activeId(ctx: Context): String =
        prefs(ctx).getString("api_active_pc", "") ?: ""

    fun setActive(ctx: Context, id: String) {
        prefs(ctx).edit().putString("api_active_pc", id).apply()
    }

    /** 作业布置给谁：默认跟“接收谁的数据”一致（当前激活电脑）。 */
    fun homeworkTarget(ctx: Context): String {
        val stored = prefs(ctx).getString("api_homework_target", "") ?: ""
        if (stored.isNotBlank() && find(ctx, stored) != null) return stored
        return activeId(ctx)
    }

    fun setHomeworkTarget(ctx: Context, id: String) {
        prefs(ctx).edit().putString("api_homework_target", id).apply()
    }

    /** 本机在这台电脑上的角色：confirm=确认设备（可确认密钥重置），sub=订阅（只读）。 */
    fun role(ctx: Context, pcId: String): String =
        if (pcId.isBlank()) "" else prefs(ctx).getString("api_role_$pcId", "") ?: ""

    fun savePcInfo(ctx: Context, pcId: String, role: String, isResetDevice: Boolean) {
        if (pcId.isBlank()) return
        prefs(ctx).edit()
            .putString("api_role_$pcId", role)
            .putBoolean("api_reset_$pcId", isResetDevice)
            .apply()
    }

    // ---- 3.0.0 班级身份（班主任 / 老师 / 科目） ----
    fun classId(ctx: Context): String =
        prefs(ctx).getString("api_class_id", "") ?: ""

    fun classRole(ctx: Context): String =
        prefs(ctx).getString("api_class_role", "") ?: ""

    fun classSubject(ctx: Context): String =
        prefs(ctx).getString("api_class_subject", "") ?: ""

    fun classPcId(ctx: Context): String =
        prefs(ctx).getString("api_class_pc", "") ?: ""

    fun setClassInfo(ctx: Context, classId: String, role: String, subject: String, pcId: String) {
        prefs(ctx).edit()
            .putString("api_class_id", classId)
            .putString("api_class_role", role)
            .putString("api_class_subject", subject)
            .putString("api_class_pc", pcId)
            .apply()
    }

    fun clearClassInfo(ctx: Context) {
        prefs(ctx).edit()
            .remove("api_class_id").remove("api_class_role")
            .remove("api_class_subject").remove("api_class_pc")
            .apply()
    }
}

/**
 * 官网后端客户端（替代 Gitee 中继）：
 * 每 8 秒拉一次自己那份加密快照，确认结果加密后回传。
 */
class ApiClient(
    private val ctx: Context,
    private val onSnapshot: (JSONObject) -> Unit,
    private val onStatus: (String, Boolean) -> Unit,
    private val onBindRequest: (JSONObject) -> Unit,
    private val onTeacherRequest: (JSONObject) -> Unit = {},
) {
    companion object {
        // RFC 3526 group 14，与电脑端 cloud_relay.py 的 P 完全一致
        val P: BigInteger = BigInteger(
            "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74" +
                    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14" +
                    "374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406" +
                    "B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A1" +
                    "63BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356" +
                    "208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E" +
                    "462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2B" +
                    "CBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FF" +
                    "FFFFFFFFFFFFFF", 16)

        // 快照未变化时服务端只回一个小包；5 秒一轮足够及时，退到后台时 onStop 会停掉
        private const val IDLE_GAP_MS = 5000L
        // 推送长连接在线时只保留 30 秒兜底轮询（变化由服务端即时推来）
        private const val STREAM_GAP_MS = 30_000L
        private const val ERROR_GAP_MS = 5000L
        private const val MAX_ERROR_GAP_MS = 60_000L
        private const val ROLE_REFRESH_GAP = 60_000L

        class HttpError(val code: Int, message: String) : Exception(message)

        fun request(
            ctx: Context, method: String, path: String,
            body: JSONObject? = null, auth: Boolean = true,
        ): JSONObject {
            var lastError: Exception? = null
            for (base in ApiStore.bases(ctx)) {
                try {
                    val json = requestOnce(ctx, base, method, path, body, auth)
                    ApiStore.markBase(base)
                    return json
                } catch (e: HttpError) {
                    // 4xx 是业务错误，换域名也没用；5xx 才继续兜底
                    if (e.code < 500) throw e
                    lastError = e
                } catch (e: java.io.IOException) {
                    lastError = e
                }
            }
            throw lastError ?: HttpError(0, "官网后端不可达")
        }

        private fun requestOnce(
            ctx: Context, base: String, method: String, path: String,
            body: JSONObject?, auth: Boolean,
        ): JSONObject {
            val conn = (URL(base + path).openConnection() as HttpURLConnection)
            try {
                conn.requestMethod = method
                conn.connectTimeout = 6000
                conn.readTimeout = 8000
                if (auth) {
                    conn.setRequestProperty("X-Device-Id", ApiStore.deviceId(ctx))
                    conn.setRequestProperty("Authorization", "Bearer " + ApiStore.secret(ctx))
                }
                if (body != null) {
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", "application/json")
                    conn.outputStream.use { it.write(body.toString().toByteArray()) }
                }
                val code = conn.responseCode
                val stream = if (code in 200..299) conn.inputStream else conn.errorStream
                val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
                val json = if (text.isBlank()) JSONObject() else JSONObject(text)
                if (code !in 200..299) {
                    throw HttpError(code, json.optString("error", "HTTP $code"))
                }
                return json
            } finally {
                conn.disconnect()
            }
        }

        /**
         * 收件箱：电脑端输入本机设备 ID 发起绑定后，申请会出现在这里；
         * 由用户在手机上点「同意」后才真正绑定。
         */
        fun inbox(ctx: Context): JSONArray {
            ensureDevice(ctx)
            return request(ctx, "GET", "/api/pair/inbox")
                .optJSONArray("requests") ?: JSONArray()
        }

        /** 同意/拒绝某次绑定；同意时带上本机公钥，电脑端靠它派生会话密钥。 */
        fun decide(ctx: Context, requestId: String, approve: Boolean): JSONObject {
            ensureDevice(ctx)
            val body = JSONObject().put("approve", approve)
            if (approve) {
                body.put("pub", RelayCrypto.publicValue(ApiStore.priv(ctx), P).toString(16))
            }
            return request(ctx, "POST", "/api/pair/inbox/$requestId/decide", body)
        }

        private fun ensureDevice(ctx: Context) {
            if (ApiStore.deviceId(ctx).isNotBlank() && ApiStore.secret(ctx).isNotBlank()) return
            val res = request(
                ctx, "POST", "/api/register",
                JSONObject().put("kind", "phone").put("name", android.os.Build.MODEL),
                auth = false,
            )
            ApiStore.saveDevice(ctx, res.getString("deviceId"), res.getString("secret"))
            RelayLog.log("官网云端：手机端已注册")
        }

        /**
         * 手机主动订阅：输入电脑端设备 ID，把自己的公钥登记到那台电脑，
         * 电脑下一轮就会开始给本机加密上传数据与作业。可添加多台、随时切换。
         */
        fun subscribe(ctx: Context, pcIdInput: String): JSONObject {
            val pcId = pcIdInput.trim()
            if (pcId.isBlank()) throw IllegalArgumentException("请输入电脑 ID")
            ensureDevice(ctx)
            val body = JSONObject()
                .put("pub", RelayCrypto.publicValue(ApiStore.priv(ctx), P).toString(16))
                .put("name", android.os.Build.MODEL)
            return request(ctx, "POST", "/api/pc/$pcId/subscribe", body)
        }

        /**
         * 电脑信息：返回里带 role（confirm=确认设备，sub=订阅只读）与 isResetDevice，
         * 换绑后旧手机在后端会被降级成 sub。
         */
        fun pcInfo(ctx: Context, pcIdInput: String): JSONObject {
            val pcId = pcIdInput.trim()
            if (pcId.isBlank()) throw IllegalArgumentException("电脑 ID 不能为空")
            ensureDevice(ctx)
            return request(ctx, "GET", "/api/pc/$pcId")
        }

        // ---- 3.0.0 班级 / 审批 / 家长账号 ----
        private fun enc(value: String): String =
            java.net.URLEncoder.encode(value, "UTF-8")

        /** 公开查询：班级名与学生名单（家长选人、老师确认班级用）。 */
        fun classLookup(ctx: Context, classId: String): JSONObject =
            request(ctx, "GET", "/api/class/" + enc(classId.trim()), auth = false)

        /** 老师申请加入班级：申请会出现在班主任手机上，1 小时内有效。 */
        fun classJoin(ctx: Context, classId: String): JSONObject {
            ensureDevice(ctx)
            val body = JSONObject()
                .put("pub", RelayCrypto.publicValue(ApiStore.priv(ctx), P).toString(16))
                .put("name", android.os.Build.MODEL)
            return request(ctx, "POST", "/api/class/" + enc(classId.trim()) + "/join", body)
        }

        fun classMe(ctx: Context, classId: String): JSONObject {
            ensureDevice(ctx)
            return request(ctx, "GET", "/api/class/" + enc(classId.trim()) + "/me")
        }

        /** 班主任直接生效；其他老师会生成一条改科目申请。 */
        fun setClassSubject(ctx: Context, classId: String, subject: String): JSONObject {
            ensureDevice(ctx)
            return request(
                ctx, "POST", "/api/class/" + enc(classId.trim()) + "/subject",
                JSONObject().put("subject", subject),
            )
        }

        fun teacherInbox(ctx: Context): JSONArray {
            ensureDevice(ctx)
            return request(ctx, "GET", "/api/teacher/inbox").optJSONArray("requests") ?: JSONArray()
        }

        fun decideTeacher(
            ctx: Context, requestId: String, approve: Boolean, subject: String,
        ): JSONObject {
            ensureDevice(ctx)
            return request(
                ctx, "POST", "/api/teacher/inbox/" + enc(requestId) + "/decide",
                JSONObject().put("approve", approve).put("subject", subject),
            )
        }

        fun parents(ctx: Context, classId: String): JSONArray {
            ensureDevice(ctx)
            return request(ctx, "GET", "/api/class/" + enc(classId.trim()) + "/parents")
                .optJSONArray("accounts") ?: JSONArray()
        }

        fun createParents(ctx: Context, classId: String, accounts: JSONArray): JSONArray {
            ensureDevice(ctx)
            return request(
                ctx, "POST", "/api/class/" + enc(classId.trim()) + "/parents",
                JSONObject().put("accounts", accounts),
            ).optJSONArray("accounts") ?: JSONArray()
        }

        fun deleteParent(ctx: Context, classId: String, accountId: String) {
            ensureDevice(ctx)
            request(ctx, "DELETE", "/api/class/" + enc(classId.trim()) + "/parents/" + enc(accountId))
        }

        fun unbindParent(ctx: Context, classId: String, accountId: String) {
            ensureDevice(ctx)
            request(
                ctx, "POST",
                "/api/class/" + enc(classId.trim()) + "/parents/" + enc(accountId) + "/unbind",
                JSONObject(),
            )
        }

        fun setTeacherSubject(ctx: Context, classId: String, phoneId: String, subject: String) {
            ensureDevice(ctx)
            request(
                ctx, "POST",
                "/api/class/" + enc(classId.trim()) + "/teachers/" + enc(phoneId) + "/subject",
                JSONObject().put("subject", subject),
            )
        }

        fun removeTeacher(ctx: Context, classId: String, phoneId: String) {
            ensureDevice(ctx)
            request(ctx, "DELETE", "/api/class/" + enc(classId.trim()) + "/teachers/" + enc(phoneId))
        }

        /**
         * 布置作业：把作业加密后发到已绑定的电脑（与确认消息同一条通道）。
         * 未绑定电脑时直接报错，符合“任何同步都必须绑定”的规则。
         */
        fun sendHomework(ctx: Context, pcId: String, payload: JSONObject): JSONObject {
            val targetId = pcId.ifBlank { ApiStore.activeId(ctx) }
            if (targetId.isBlank()) throw IllegalStateException("尚未绑定电脑，无法布置作业")
            val pc = ApiStore.find(ctx, targetId)
                ?: throw IllegalStateException("尚未绑定该电脑")
            if (pc.pub.isBlank()) throw IllegalStateException("电脑公钥缺失，请重新绑定")
            ensureDevice(ctx)
            val key = RelayCrypto.deriveKey(
                BigInteger(pc.pub, 16), ApiStore.priv(ctx), P
            )
            val body = JSONObject().put(
                "cipher", RelayCrypto.encrypt(key, payload.toString())
            )
            return request(ctx, "POST", "/api/pc/$targetId/actions", body)
        }
    }

    private val handler = Handler(Looper.getMainLooper())
    private var running = false
    private var thread: Thread? = null
    // 快照推送长连接：收到事件只是唤醒轮询线程立即拉一次
    private var streamThread: Thread? = null
    private var streamConn: HttpURLConnection? = null
    @Volatile private var streamGen = 0
    @Volatile private var streamOnline = false
    private var lastStatus = ""
    private val pendingDecisions = ArrayList<JSONObject>()
    private var lastRolePc = ""
    private var lastRoleAt = 0L
    private var lastTeacherPoll = 0L
    // 上一次拿到的快照版本：带 since/etag 请求，服务端未变化时不再下发整份密文
    @Volatile private var lastSnapAt = 0L
    private var lastSnapEtag = ""
    private var errorStreak = 0
    // 已经弹过窗的绑定申请：手机没点之前不重复弹
    private val shownRequests = HashSet<String>()

    fun start() {
        if (running) return
        running = true
        RelayLog.log("官网云端启动：${ApiStore.effective(ctx)} / ${ApiStore.activeId(ctx).take(8)}")
        thread = Thread({ loop() }, "api-cloud").apply {
            isDaemon = true
            start()
        }
        streamThread = Thread({ streamLoop(++streamGen) }, "api-cloud-stream").apply {
            isDaemon = true
            start()
        }
    }

    fun stop() {
        running = false
        streamGen++
        thread?.interrupt()
        thread = null
        streamThread?.interrupt()
        streamThread = null
        try { streamConn?.disconnect() } catch (_: Exception) {}
        streamConn = null
    }

    fun enqueueDecision(id: String, approve: Boolean) {
        synchronized(pendingDecisions) {
            pendingDecisions.add(JSONObject().put("id", id).put("approve", approve))
        }
        thread?.interrupt()
    }

    /**
     * 长连接：电脑端一上传，服务端立刻推一条事件，这里把轮询线程叫醒立即拉取，
     * 变化 1 秒内就能看到。断线（服务端重启、网络切换）按 1s→2s→…→15s 退避重连，
     * 重连时带 since 补拉，断线期间的变化不会丢。
     */
    private fun streamLoop(gen: Int) {
        var backoff = 1000L
        while (alive(gen)) {
            val pcId = ApiStore.activeId(ctx)
            if (pcId.isBlank() || ApiStore.deviceId(ctx).isBlank()) {
                if (!sleepQuiet(3000, gen)) return
                continue
            }
            var conn: HttpURLConnection? = null
            var online = false
            try {
                val query = if (lastSnapAt > 0L) "?since=$lastSnapAt" else ""
                conn = URL(ApiStore.effective(ctx) + "/api/pc/$pcId/stream$query")
                    .openConnection() as HttpURLConnection
                streamConn = conn
                conn.requestMethod = "GET"
                conn.connectTimeout = 6000
                // 服务端 20 秒一次心跳，120 秒都没数据说明连接已死
                conn.readTimeout = 120_000
                conn.setRequestProperty("X-Device-Id", ApiStore.deviceId(ctx))
                conn.setRequestProperty("Authorization", "Bearer " + ApiStore.secret(ctx))
                conn.setRequestProperty("Accept", "text/event-stream")
                val code = conn.responseCode
                if (code !in 200..299) {
                    // 未授权/被解绑：交给轮询线程提示，过一会儿再试
                    if (!sleepQuiet(15_000, gen)) return
                    continue
                }
                online = true
                streamOnline = true
                backoff = 1000L
                val reader = conn.inputStream.bufferedReader()
                val data = StringBuilder()
                while (alive(gen)) {
                    val line = reader.readLine() ?: break
                    if (line.isEmpty()) {
                        if (data.isNotEmpty()) {
                            onStreamEvent(data.toString())
                            data.setLength(0)
                        }
                    } else if (line.startsWith("data:")) {
                        data.append(line.substring(5).trim())
                    }
                    // 冒号开头的是心跳注释，忽略即可
                }
            } catch (_: Exception) {
                // 断线：下面统一退避重连
            } finally {
                try { conn?.disconnect() } catch (_: Exception) {}
                streamConn = null
                streamOnline = false
            }
            if (!alive(gen)) return
            val wait = if (online) 500L else backoff
            if (!sleepQuiet(wait + (0..800).random(), gen)) return
            if (!online) backoff = (backoff * 2).coerceAtMost(15_000L)
        }
    }

    private fun onStreamEvent(text: String) {
        val msg = try { JSONObject(text) } catch (_: Exception) { return }
        if (msg.optBoolean("hello")) return
        val phoneId = msg.optString("phoneId")
        if (phoneId.isNotEmpty() && phoneId != ApiStore.deviceId(ctx)) return
        val at = msg.optLong("updatedAt", 0L)
        // 版本号不比本地新就不用跑一轮
        if (at > 0L && at <= lastSnapAt) return
        thread?.interrupt()
    }

    private fun alive(gen: Int): Boolean = running && gen == streamGen

    /** 可被 stop() 打断的等待；返回 false 表示已经停止。 */
    private fun sleepQuiet(ms: Long, gen: Int): Boolean {
        return try {
            Thread.sleep(ms)
            alive(gen)
        } catch (_: InterruptedException) {
            alive(gen)
        }
    }

    private fun status(text: String, ok: Boolean) {
        if (!running) return
        if (text != lastStatus) {
            lastStatus = text
            RelayLog.log("状态：$text")
        }
        handler.post { onStatus(text, ok) }
    }

    private fun loop() {
        while (running) {
            val started = System.currentTimeMillis()
            var ok = true
            try {
                pollInbox()
                tick()
            } catch (e: HttpError) {
                ok = false
                when (e.code) {
                    403 -> {
                        ApiStore.setActive(ctx, "")
                        status("已被电脑端解绑，等待重新绑定", true)
                    }
                    401 -> {
                        ApiStore.clearDevice(ctx)
                        status("云端身份失效，正在重新注册…", false)
                    }
                    else -> status("官网云端异常：${e.message}", false)
                }
            } catch (e: Exception) {
                ok = false
                status("官网云端不可达：${e.message ?: e.javaClass.simpleName}", false)
            }
            // 成功：5 秒一轮；连续失败：5s→10s→20s→40s→60s 指数退避
            val spent = System.currentTimeMillis() - started
            if (ok) {
                errorStreak = 0
            } else {
                errorStreak = (errorStreak + 1).coerceAtMost(4)
            }
            val gap = when {
                !ok -> (ERROR_GAP_MS shl errorStreak).coerceAtMost(MAX_ERROR_GAP_MS)
                streamOnline -> STREAM_GAP_MS
                else -> IDLE_GAP_MS
            }
            try {
                Thread.sleep((gap - spent).coerceAtLeast(1000L))
            } catch (_: InterruptedException) {
            }
        }
    }

    /** 轮询绑定收件箱：电脑端发起后在这里弹窗确认。 */
    private fun pollInbox() {
        val arr = inbox(ctx)
        for (i in 0 until arr.length()) {
            val item = arr.optJSONObject(i) ?: continue
            val rid = item.optString("requestId")
            if (rid.isEmpty()) continue
            val fresh = synchronized(shownRequests) { shownRequests.add(rid) }
            if (!fresh) continue
            handler.post { if (running) onBindRequest(item) }
        }
    }

    private fun tick() {
        val pcId = ApiStore.activeId(ctx)
        if (pcId.isBlank()) {
            status("官网云端在线 · 等待电脑端绑定", true)
            return
        }
        val pc = ApiStore.find(ctx, pcId)
        if (pc == null || pc.pub.isBlank()) {
            status("官网云端在线 · 需要重新绑定电脑", true)
            return
        }
        ensureDevice(ctx)
        refreshRole(pcId)

        val k = RelayCrypto.deriveKey(
            BigInteger(pc.pub, 16), ApiStore.priv(ctx), P
        )

        val query = if (lastSnapAt > 0L) {
            "?since=$lastSnapAt&etag=" +
                java.net.URLEncoder.encode(lastSnapEtag, "UTF-8")
        } else {
            ""
        }
        val res = request(ctx, "GET", "/api/pc/$pcId/snapshot$query")
        if (!res.optBoolean("exists")) {
            status("官网云端 · 等待电脑上传…", false)
        } else if (!res.optBoolean("changed", true)) {
            // 未变化：服务端只回了 updatedAt/etag，不下载、不解密
            lastSnapAt = res.optLong("updatedAt", lastSnapAt)
            status("官网云端 · 已连接", true)
        } else {
            try {
                val json = JSONObject(RelayCrypto.decrypt(k, res.getString("cipher")))
                lastSnapAt = res.optLong("updatedAt", System.currentTimeMillis())
                lastSnapEtag = res.optString("etag")
                if (running) handler.post { onSnapshot(json) }
                status("官网云端 · 已连接", true)
            } catch (_: Exception) {
                status("官网云端 · 等待电脑端刷新…", false)
            }
        }

        flushDecisions(pcId, k)
    }

    /** 角色（confirm/sub）只用于展示与拦截确认操作，60 秒刷新一次即可，取不到不影响同步。 */
    private fun refreshRole(pcId: String) {
        val now = System.currentTimeMillis()
        if (pcId != lastRolePc || now - lastRoleAt >= ROLE_REFRESH_GAP) {
            lastRolePc = pcId
            lastRoleAt = now
            try {
                val info = pcInfo(ctx, pcId)
                ApiStore.savePcInfo(ctx, pcId, info.optString("role"), info.optBoolean("isResetDevice"))
                val cls = info.optString("classId")
                if (cls.isNotBlank()) {
                    // 3.0.0：班主任 / 任课老师身份与学科，作业页据此限制科目
                    ApiStore.setClassInfo(
                        ctx, cls,
                        if (info.optBoolean("isHead")) "head" else info.optString("memberRole"),
                        info.optString("subject"), pcId,
                    )
                }
                // 班主任：拉一次待审批的加入 / 改科目申请
                if (info.optBoolean("isHead") && now - lastTeacherPoll >= ROLE_REFRESH_GAP) {
                    lastTeacherPoll = now
                    val arr = teacherInbox(ctx)
                    for (i in 0 until arr.length()) {
                        val item = arr.optJSONObject(i) ?: continue
                        val rid = item.optString("requestId")
                        if (rid.isEmpty()) continue
                        val fresh = synchronized(shownRequests) { shownRequests.add(rid) }
                        if (fresh) handler.post { if (running) onTeacherRequest(item) }
                    }
                }
            } catch (_: Exception) {
            }
        }
    }

    private fun flushDecisions(pcId: String, k: javax.crypto.spec.SecretKeySpec) {
        val list = synchronized(pendingDecisions) {
            if (pendingDecisions.isEmpty()) return
            ArrayList(pendingDecisions)
        }
        val payload = JSONObject()
            .put("ts", System.currentTimeMillis() / 1000)
            .put("decisions", JSONArray(list))
        request(
            ctx, "POST", "/api/pc/$pcId/actions",
            JSONObject().put("cipher", RelayCrypto.encrypt(k, payload.toString())),
        )
        synchronized(pendingDecisions) { pendingDecisions.removeAll(list) }
        RelayLog.log("已回传确认结果 ${list.size} 条")
    }
}
