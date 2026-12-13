package com.example.timetable

import android.content.Context
import org.json.JSONObject
import java.math.BigInteger
import java.net.HttpURLConnection
import java.net.URL

/**
 * 连接调度：
 * 1. 启动时并行发起「局域网探测」和「Gitee 云同步」，谁先拿到数据用谁
 * 2. 局域网探测超时 1.2 秒，失败就落到云同步
 * 3. 云同步期间每 45 秒静默探测一次上次可用的地址，通了自动切回直连
 */
class ConnectionManager(
    private val ctx: Context,
    private val onSnapshot: (JSONObject) -> Unit,
    private val onStatus: (String, Boolean) -> Unit,
    private val onApproval: (String, String, String) -> Unit,
    private val onBindRequest: (JSONObject) -> Unit,
    private val onTeacherRequest: (JSONObject) -> Unit = {},
) {
    companion object {
        const val MODE_NONE = "none"
        const val MODE_LAN = "lan"
        const val MODE_CLOUD = "cloud"

        const val KEY_URL = "server_url"
        private const val KEY_LAST = "last_lan_url"
        private const val KEY_LAN_PC_ID = "lan_pc_id"
        private const val KEY_OWNER = "gitee_owner"
        private const val KEY_REPO = "gitee_repo"
        private const val KEY_BRANCH = "gitee_branch"
        private const val KEY_TOKEN = "gitee_token"
        private const val KEY_ANSWERED = "answered_approvals"

        private const val LAN_PROBE_TIMEOUT = 1200
        private const val LAN_RETRY_GAP = 45000L

        /** 未授权（403）时的重试间隔：慢一点，别狂刷电脑端 */
        private const val LAN_RETRY_GAP_UNAUTHORIZED = 10_000L
        private const val PAIR_POLL_GAP = 2_000L
        private const val PAIR_TIMEOUT = 120_000L

        const val MSG_LAN_UNAUTHORIZED = "局域网未授权 · 请在设置里输入电脑 ID 配对"
    }

    private val prefs = ctx.getSharedPreferences("lan_config", Context.MODE_PRIVATE)
    private val lock = Any()

    @Volatile
    var mode: String = MODE_NONE
        private set

    val modeLabel: String
        get() = when (mode) {
            MODE_LAN -> "局域网"
            MODE_CLOUD -> "云同步"
            else -> ""
        }

    @Volatile private var running = false
    /** 电脑端要求设备授权，本机还没配对（403） */
    @Volatile private var unauthorized = false
    private val pairing = java.util.concurrent.atomic.AtomicBoolean(false)
    private var lan: LanClient? = null
    private var watcher: ApprovalWatcher? = null
    private var cloud: CloudClient? = null
    private var api: ApiClient? = null
    private var apiFails = 0
    private var lanConnected = false
    private var probeThread: Thread? = null
    private val shownApprovals = HashSet<String>()
    // 已点过“同意/拒绝”的请求：电脑端清理前不再重复弹窗（存本地，重启 App 也不重复弹）
    private val answered: MutableSet<String> =
        (prefs.getStringSet(KEY_ANSWERED, null) ?: emptySet<String>()).toMutableSet()

    private val defaultToken: String = BuildConfig.RELAY_TOKEN

    /** 手机端私钥持久化：App 重启后公钥不变，电脑端已协商的密钥继续可用。 */
    private val phonePriv: BigInteger by lazy {
        val stored = prefs.getString("relay_priv", "") ?: ""
        if (stored.length >= 32) {
            try {
                BigInteger(stored, 16)
            } catch (_: Exception) {
                RelayCrypto.randomPrivate()
            }
        } else {
            RelayCrypto.randomPrivate().also {
                prefs.edit().putString("relay_priv", it.toString(16)).apply()
            }
        }
    }

    // ---------------- 配置 ----------------
    fun cloudConfig(): CloudConfig = CloudConfig(
        owner = prefs.getString(KEY_OWNER, "lu-yuhan20140623") ?: "lu-yuhan20140623",
        repo = prefs.getString(KEY_REPO, "710") ?: "710",
        branch = prefs.getString(KEY_BRANCH, "master") ?: "master",
        token = prefs.getString(KEY_TOKEN, defaultToken) ?: defaultToken,
    )

    fun saveConfig(lanUrl: String, cfg: CloudConfig) {
        prefs.edit()
            .putString(KEY_URL, lanUrl.trim())
            .putString(KEY_OWNER, cfg.owner.trim())
            .putString(KEY_REPO, cfg.repo.trim())
            .putString(KEY_BRANCH, cfg.branch.trim().ifEmpty { "master" })
            .putString(KEY_TOKEN, cfg.token.trim().ifEmpty { defaultToken })
            .apply()
    }

    fun lanUrl(): String = prefs.getString(KEY_URL, "") ?: ""

    fun saveLanUrl(url: String) {
        prefs.edit().putString(KEY_URL, url.trim()).apply()
    }

    /** 局域网电脑 ID：电脑端「设置 → 局域网」里显示，首次连接需配对 */
    fun lanPcId(): String = prefs.getString(KEY_LAN_PC_ID, "") ?: ""

    fun saveLanPcId(pcId: String) {
        prefs.edit().putString(KEY_LAN_PC_ID, pcId.trim()).apply()
    }

    private fun lanCandidate(): String {
        val manual = lanUrl()
        if (manual.isNotBlank()) return manual
        return prefs.getString(KEY_LAST, "") ?: ""
    }

    // ---------------- 生命周期 ----------------
    fun start() {
        if (running) return
        running = true
        val cfg = cloudConfig()
        // 没绑定电脑时也要连官网：电脑端发起的绑定申请要在收件箱里收到
        startCloud(cfg)

        // 任何数据同步都必须先绑定电脑：未绑定时只保持官网在线等待绑定
        val bound = ApiStore.activeId(ctx).isNotBlank()
        val target = lanCandidate()
        if (bound && target.isNotBlank()) {
            Thread({
                if (probe(target) && running) {
                    switchToLan(target)
                } else if (unauthorized && running) {
                    onStatus(MSG_LAN_UNAUTHORIZED, false)
                } else if (!cfg.configured && running && mode == MODE_NONE) {
                    onStatus("局域网连接失败 · 点此设置", false)
                }
            }, "lan-probe").apply { isDaemon = true; start() }
        } else if (!bound) {
            onStatus("未绑定电脑 · 点此设置", false)
        } else if (!cfg.configured) {
            onStatus("未连接 · 点此设置电脑地址或云同步", false)
        }
        startProbeLoop()
    }

    fun restart() {
        stop()
        start()
    }

    fun stop() {
        running = false
        synchronized(lock) {
            lan?.stop(); lan = null
            watcher?.stop(); watcher = null
            cloud?.stop(); cloud = null
            api?.stop(); api = null
            lanConnected = false
            mode = MODE_NONE
        }
        probeThread = null
    }

    @Synchronized
    fun postDecision(id: String, approve: Boolean) {
        if (mode == MODE_LAN) {
            watcher?.postDecision(id, approve)
        } else {
            // 不要在这里移出 shownApprovals：电脑端还没处理完时，
            // 下一轮快照会把同一个请求又弹一次
            answered.add(id)
            persistAnswered()
            val a = api
            if (a != null) a.enqueueDecision(id, approve)
            else cloud?.enqueueDecision(id, approve)
        }
    }

    private fun persistAnswered() {
        prefs.edit().putStringSet(KEY_ANSWERED, HashSet(answered)).apply()
    }

    // ---------------- 局域网 ----------------
    private fun probe(url: String): Boolean {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL("$url/api/ping").openConnection() as HttpURLConnection).apply {
                connectTimeout = LAN_PROBE_TIMEOUT
                readTimeout = LAN_PROBE_TIMEOUT
                setRequestProperty("X-Device-Id", ApiStore.deviceId(ctx))
            }
            val code = conn.responseCode
            if (code == HttpURLConnection.HTTP_FORBIDDEN) {
                unauthorized = true
                false
            } else {
                code == HttpURLConnection.HTTP_OK
            }
        } catch (_: Exception) {
            false
        } finally {
            conn?.disconnect()
        }
    }

    @Synchronized
    private fun switchToLan(url: String) {
        if (!running) return
        cloud?.stop()
        cloud = null
        api?.stop()
        api = null
        lan?.stop()
        watcher?.stop()
        lanConnected = false
        unauthorized = false
        mode = MODE_LAN
        val base = url.trimEnd('/')
        val deviceId = ApiStore.deviceId(ctx)

        lan = LanClient(
            deviceId = deviceId,
            onSnapshot = { json ->
                lanConnected = true
                prefs.edit().putString(KEY_LAST, base).apply()
                mode = MODE_LAN
                handleSnapshot(json)
            },
            onStatus = { text, ok ->
                onStatus(text, ok)
                if (text == MSG_LAN_UNAUTHORIZED) unauthorized = true
                if (!ok && lanConnected && running && text != MSG_LAN_UNAUTHORIZED) {
                    fallbackToCloud()
                }
            },
        ).also { it.start(base) }

        watcher = ApprovalWatcher(base, deviceId) { id, title, detail ->
            onApproval(id, title, detail)
        }.also { it.start() }
    }

    // ---------------- 配对 ----------------
    /**
     * 局域网配对：POST /api/pair 后每 2 秒轮询状态，approved 后立刻切到局域网；
     * 120 秒超时或电脑端拒绝则回调失败。回调在后台线程执行。
     */
    fun pairLan(pcIdInput: String, onResult: (Boolean, String) -> Unit) {
        val pcId = pcIdInput.trim()
        if (pcId.isBlank()) {
            onResult(false, "请先输入电脑 ID")
            return
        }
        val base = lanCandidate().trimEnd('/')
        if (base.isBlank()) {
            onResult(false, "请先填写电脑地址")
            return
        }
        if (!pairing.compareAndSet(false, true)) {
            onResult(false, "正在配对，请稍候…")
            return
        }
        Thread({
            try {
                val deviceId = ensureDeviceId()
                if (deviceId.isBlank()) {
                    onResult(false, "本机还没有设备 ID，请先联网打开一次「云端绑定」")
                    return@Thread
                }
                saveLanPcId(pcId)
                val body = JSONObject()
                    .put("pc_id", pcId)
                    .put("device_id", deviceId)
                    .put("name", android.os.Build.MODEL)
                val first = lanRequest(base, "POST", "/api/pair", deviceId, body)
                if (first.first == HttpURLConnection.HTTP_FORBIDDEN) {
                    onResult(false, first.second.optString("error").ifBlank { "电脑 ID 不正确" })
                    return@Thread
                }
                if (first.first !in 200..299) {
                    onResult(false, "配对失败：" + first.second.optString("error", "HTTP ${first.first}"))
                    return@Thread
                }
                when (first.second.optString("status")) {
                    "approved" -> {
                        unauthorized = false
                        if (running) switchToLan(base)
                        onResult(true, "已授权")
                        return@Thread
                    }
                }
                val rid = first.second.optString("id")
                if (rid.isBlank()) {
                    onResult(false, "配对失败：电脑端没有返回请求 ID")
                    return@Thread
                }
                var message = ""
                val deadline = System.currentTimeMillis() + PAIR_TIMEOUT
                while (System.currentTimeMillis() < deadline) {
                    try {
                        Thread.sleep(PAIR_POLL_GAP)
                    } catch (_: InterruptedException) {
                        break
                    }
                    val res = try {
                        lanRequest(base, "GET", "/api/pair/status?id=$rid", deviceId, null)
                    } catch (_: Exception) {
                        continue
                    }
                    if (res.first !in 200..299) continue
                    when (res.second.optString("status")) {
                        "approved" -> {
                            unauthorized = false
                            if (running) switchToLan(base)
                            onResult(true, "已授权")
                            return@Thread
                        }
                        "denied" -> {
                            message = "电脑端已拒绝配对"
                            break
                        }
                        "expired" -> {
                            message = "配对请求已过期，请重新发起"
                            break
                        }
                    }
                }
                onResult(false, message.ifBlank { "等待电脑端确认超时（120 秒）" })
            } catch (e: Exception) {
                onResult(false, "配对失败：${e.message ?: e.javaClass.simpleName}")
            } finally {
                pairing.set(false)
            }
        }, "lan-pair").apply { isDaemon = true; start() }
    }

    /** 本机设备 ID：还没注册过就先走一次云端注册（需要联网）。 */
    private fun ensureDeviceId(): String {
        if (ApiStore.deviceId(ctx).isNotBlank()) return ApiStore.deviceId(ctx)
        try {
            ApiClient.inbox(ctx)
        } catch (_: Exception) {
        }
        return ApiStore.deviceId(ctx)
    }

    private fun lanRequest(
        base: String, method: String, path: String,
        deviceId: String, body: JSONObject?,
    ): Pair<Int, JSONObject> {
        val conn = (URL(base + path).openConnection() as HttpURLConnection)
        try {
            conn.requestMethod = method
            conn.connectTimeout = 4000
            conn.readTimeout = 6000
            conn.setRequestProperty("X-Device-Id", deviceId)
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            val json = try {
                if (text.isBlank()) JSONObject() else JSONObject(text)
            } catch (_: Exception) {
                JSONObject()
            }
            return code to json
        } finally {
            conn.disconnect()
        }
    }

    // ---------------- 云同步 ----------------
    private fun startCloud(cfg: CloudConfig) {
        synchronized(lock) {
            cloud?.stop(); cloud = null
            api?.stop(); api = null
            // 官网后端是主通道；连续失败且配了 Gitee 令牌时再兜底切中继
            startApiLocked(cfg)
        }
    }

    /** 官网后端：连续失败约 1 分钟且配了 Gitee 令牌时自动切到中继兜底。 */
    private fun startApiLocked(cfg: CloudConfig) {
        mode = MODE_CLOUD
        apiFails = 0
        api = ApiClient(
            ctx,
            onSnapshot = { json -> if (mode == MODE_CLOUD) handleSnapshot(json) },
            onStatus = { text, ok ->
                if (ok) {
                    apiFails = 0
                } else {
                    apiFails++
                    if (apiFails >= 8 && cfg.configured && running) {
                        RelayLog.log("官网后端连续失败，改用 Gitee 中继")
                        synchronized(lock) {
                            api?.stop(); api = null
                            if (mode == MODE_CLOUD) startGiteeLocked(cfg)
                        }
                    }
                }
                if (mode == MODE_CLOUD) onStatus(text, ok)
            },
            onBindRequest = { item -> onBindRequest(item) },
            onTeacherRequest = { item -> onTeacherRequest(item) },
        ).also { it.start() }
    }

    private fun startGiteeLocked(cfg: CloudConfig) {
        // Gitee 中继没有绑定环节，按“任何同步都必须绑定”的要求，未绑定时不启用
        if (ApiStore.activeId(ctx).isBlank()) {
            onStatus("未绑定电脑 · 点此设置", false)
            return
        }
        mode = MODE_CLOUD
        cloud = CloudClient(
            cfg = cfg,
            priv = phonePriv,
            onSnapshot = { json -> if (mode == MODE_CLOUD) handleSnapshot(json) },
            onStatus = { text, ok -> if (mode == MODE_CLOUD) onStatus(text, ok) },
        ).also { it.start() }
    }

    @Synchronized
    private fun fallbackToCloud() {
        if (!running) return
        lan?.stop(); lan = null
        watcher?.stop(); watcher = null
        lanConnected = false
        // 绑定需要官网在线，所以任何时候都回到云同步
        startCloud(cloudConfig())
    }

    private fun startProbeLoop() {
        if (probeThread != null) return
        probeThread = Thread({
            while (running) {
                try {
                    // 未授权时快一点重试（10 秒），正常情况 45 秒探一次
                    Thread.sleep(if (unauthorized) LAN_RETRY_GAP_UNAUTHORIZED else LAN_RETRY_GAP)
                } catch (_: InterruptedException) {
                    return@Thread
                }
                if (!running) return@Thread
                if (mode == MODE_LAN) continue
                // 未绑定电脑时不做任何同步（包括局域网直连）
                if (ApiStore.activeId(ctx).isBlank()) continue
                val target = lanCandidate()
                if (target.isBlank()) continue
                if (probe(target)) {
                    switchToLan(target)
                } else if (unauthorized) {
                    onStatus(MSG_LAN_UNAUTHORIZED, false)
                }
            }
        }, "lan-retry").apply { isDaemon = true; start() }
    }

    // ---------------- 快照与审批 ----------------
    @Synchronized
    private fun handleSnapshot(json: JSONObject) {
        val pending = HashSet<String>()
        // 局域网模式由 ApprovalWatcher 轮询，避免同一个请求弹两次
        val arr = if (mode == MODE_CLOUD) json.optJSONArray("approvals") else null
        if (arr != null) {
            for (i in 0 until arr.length()) {
                val item = arr.optJSONObject(i) ?: continue
                val id = item.optString("id")
                if (id.isEmpty()) continue
                pending.add(id)
                if (shownApprovals.add(id) && !answered.contains(id)) {
                    onApproval(id, item.optString("title"), item.optString("detail"))
                }
            }
        }
        shownApprovals.retainAll(pending)
        if (answered.retainAll(pending)) persistAnswered()
        onSnapshot(json)
    }
}
