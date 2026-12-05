package com.example.timetable.teacher

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat

/** 常驻前台服务：局域网服务、云端同步、插件事件与课节状态监控。 */
class TeacherService : Service() {
    companion object {
        private const val CHANNEL_ID = "timetable_teacher"
        private const val NOTIFICATION_ID = 1
        private var syncThread: Thread? = null

        fun start(context: Context) {
            val intent = Intent(context, TeacherService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(intent)
            else context.startService(intent)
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
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun createChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java) ?: return
        if (manager.getNotificationChannel(CHANNEL_ID) != null) return
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "课程表后台服务", NotificationManager.IMPORTANCE_LOW).apply {
                description = "保持局域网服务与云端同步运行"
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
