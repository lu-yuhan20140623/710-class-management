package com.example.timetable.desktop

/**
 * 局域网只读服务：监听、路由、SSE 推送全部由核心实现（net.lan.*），
 * 此处只保留界面需要的启动 / 停止 / 状态查询。
 */
object LanServer {
    private const val DEFAULT_PORT = 8765

    @Volatile
    var running: Boolean = false
        private set

    @Volatile
    var port: Int = DEFAULT_PORT
        private set

    fun start(port: Int = configuredPort()): String? {
        if (running) return "服务已经在运行"
        val result = NativeCore.call("net.lan.start", linkedMapOf("port" to port)).asList()
        if (result.getOrNull(0) != true) {
            return result.getOrNull(1)?.toString().orEmpty().ifBlank { "端口 $port 启动失败" }
        }
        refresh()
        return null
    }

    fun stop() {
        NativeCore.call("net.lan.stop")
        refresh()
    }

    fun url(): String = NativeCore.call("net.lan.base_url")?.toString().orEmpty()

    fun configuredPort(): Int =
        ((NativeCore.call("net.lan.configured_port") as? Number)?.toInt() ?: DEFAULT_PORT)
            .takeIf { it in 1024..65535 } ?: DEFAULT_PORT

    /** 核心的监听线程会在数据或课节状态变化时主动推送 SSE，界面无需再轮询。 */
    fun checkAndPublish() = Unit

    /** 兼容旧调用：事件推送同样由核心完成。 */
    fun publish(event: String, payload: Any?) = Unit

    private fun refresh() {
        val info = NativeCore.call("net.lan.status").asMap()
        running = info.flag("running")
        info.num("port", DEFAULT_PORT).takeIf { it in 1024..65535 }?.let { port = it }
    }
}
