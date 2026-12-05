package com.example.timetable.plugin

import android.widget.Toast
import kotlin.random.Random

/** 示例插件：演示主菜单、悬浮球菜单、事件总线与数据 API。 */
class Entry : TeacherPlugin {
    override val info = PluginInfo(
        id = "sample_quick_call",
        name = "快捷点名示例插件",
        version = "1.0.0",
        apiVersion = PLUGIN_API_VERSION,
        description = "演示主菜单 / 悬浮球菜单 / 数据 API / 事件总线，源码在 timetable/sample-plugin",
        author = "710",
        requires = emptyList(),
        priority = 10,
    )

    override fun register(context: PluginContext) {
        val quickCall = {
            val cls = context.data.classNames().firstOrNull().orEmpty()
            val rows = context.data.studentRows(cls)
            if (rows.isEmpty()) {
                Toast.makeText(context.androidContext, "暂无学生数据", Toast.LENGTH_SHORT).show()
            } else {
                val picked = rows[Random(System.currentTimeMillis()).nextInt(rows.size)]
                Toast.makeText(
                    context.androidContext,
                    "快捷点名：${picked["name"] ?: ""}（${picked["sid"] ?: ""}）",
                    Toast.LENGTH_LONG,
                ).show()
            }
        }
        context.ui.addMainMenu("快捷点名", 10, quickCall)
        context.ui.addScoreMenu("快捷点名", 10, quickCall)
        context.ball.addMenu("快捷点名", 10, quickCall)
        context.events.on("app_ready") { payload ->
            context.settings.set("last_ready", payload["time"]?.toString().orEmpty())
        }
    }
}
