package com.example.timetable.teacher

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat

/** 常驻前台服务：开机统计、自动更新、云端同步、局域网服务与晚辅作业弹窗。 */
class TeacherService : Service() {
    companion object {
        private const val CHANNEL_ID = "timetable_teacher"
        private const val NOTIFICATION_ID = 1
        private const val UPDATE_INTERVAL = 6 * 60 * 60 * 1000L
        private var syncThread: Thread? = null
        private var bootThread: Thread? = null

        fun start(context: Context) {
            val intent = Intent(context, TeacherService::class.java)
            runCatching {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
                else context.startService(intent)
            }
        }

        fun stop(context: Context) {
            runCatching { context.stopService(Intent(context, TeacherService::class.java)) }
        }
    }

    override fun onCreate() {
        super.onCreate()
        DataStore.context = applicationContext
        createChannel()
        startForeground(NOTIFICATION_ID, buildNotification())
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!LanServer.running && DataStore.settings().flag("lan_autostart")) {
            LanServer.start(LanServer.configuredPort())
        }
        PluginManager.ensureLoaded()
        if (syncThread?.isAlive != true) {
            syncThread = Thread({
                while (true) {
                    runCatching { CloudService.tick() }
                    Thread.sleep(2000)
                }
            }, "teacher-service-sync").apply { isDaemon = true }.also { it.start() }
        }
        // 开机任务只启动一次，全部在服务内完成，不依赖用户先打开界面
        if (bootThread?.isAlive != true) {
            bootThread = Thread({
                try {
                    Thread.sleep(2500)
                } catch (_: InterruptedException) {
                    return@Thread
                }
                runCatching { BootReportService.maybeShow(applicationContext) }
                var lastUpdate = System.currentTimeMillis()
                runCatching { UpdateService.check(applicationContext) }
                while (true) {
                    val now = System.currentTimeMillis()
                    if (now - lastUpdate >= UPDATE_INTERVAL) {
                        lastUpdate = now
                        runCatching { UpdateService.check(applicationContext) }
                    }
                    runCatching { HomeworkOverlay.maybeAutoShow(applicationContext) }
                    Thread.sleep(30_000)
                }
            }, "teacher-service-boot").apply { isDaemon = true }.also { it.start() }
        }
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun createChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java) ?: return
        if (manager.getNotificationChannel(CHANNEL_ID) != null) return
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "课程表后台服务", NotificationManager.IMPORTANCE_LOW).apply {
                description = "保持局域网服务、云端同步与开机任务运行"
            },
        )
    }

    private fun buildNotification() = NotificationCompat.Builder(this, CHANNEL_ID)
        .setSmallIcon(android.R.drawable.ic_dialog_info)
        .setContentTitle("课程表教师端")
        .setContentText("局域网与云端同步运行中")
        .setOngoing(true)
        .build()
}
