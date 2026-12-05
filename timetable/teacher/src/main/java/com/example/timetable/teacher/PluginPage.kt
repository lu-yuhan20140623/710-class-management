package com.example.timetable.teacher

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast

/** 插件管理页：安装 / 启停 / 移除 DEX 插件，并展示插件注册的菜单。 */
class PluginPage(context: Context, private val activity: Activity) : ParityPage(context) {
    private val listBox = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
    private val menuBox = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }

    init {
        val header = context.wSection("插件框架")
        header.addView(context.wText("API v1 · 插件目录：${PluginManager.pluginDir()}", 13, W_DIM))
        val row = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        row.addView(context.wButton("重新加载") { PluginManager.reload(); refresh() }, ww(1f))
        row.addView(context.wButton("从文件安装") {
            val intent = Intent(Intent.ACTION_GET_CONTENT).apply { type = "*/*" }
            runCatching { activity.startActivityForResult(intent, REQUEST_INSTALL_PLUGIN) }
                .onFailure { Toast.makeText(context, "无法打开文件选择器：${it.message}", Toast.LENGTH_SHORT).show() }
        }, ww(1f))
        row.addView(context.wButton("插件快捷菜单") { showBallMenus() }, ww(1f))
        header.addView(row)
        body.addView(header)

        val installed = context.wSection("已安装插件")
        installed.addView(listBox)
        body.addView(installed)

        val menus = context.wSection("插件主菜单")
        menus.addView(menuBox)
        body.addView(menus)
        refresh()
    }

    private fun ww(weight: Float) = LinearLayout.LayoutParams(0, WRAP_CONTENT, weight).apply { setMargins(2, 4, 2, 4) }

    fun refresh() {
        PluginManager.ensureLoaded()
        listBox.removeAllViews()
        menuBox.removeAllViews()
        val plugins = PluginManager.plugins()
        if (plugins.isEmpty()) {
            listBox.addView(context.wText("暂无插件。内置示例插件会在首次启动时自动安装。", 13, W_DIM))
        }
        plugins.forEach { plugin ->
            val card = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(W_CELL)
                setPadding(context.wdp(10), context.wdp(8), context.wdp(10), context.wdp(8))
            }
            card.addView(context.wText("${plugin.info.name}  v${plugin.info.version}", 15, W_ACCENT, true))
            card.addView(context.wText("${plugin.info.id} · ${plugin.info.author} · ${if (plugin.enabled) "已启用" else "已停用"}", 12, W_DIM))
            card.addView(context.wText(plugin.info.description, 12, W_TEXT))
            val row = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
            row.addView(context.wButton(if (plugin.enabled) "停用" else "启用") {
                PluginManager.setEnabled(plugin.info.id, !plugin.enabled)
                refresh()
            }, ww(1f))
            row.addView(context.wButton("移除") {
                Toast.makeText(context, PluginManager.remove(plugin.info.id).second, Toast.LENGTH_SHORT).show()
                refresh()
            }, ww(1f))
            card.addView(row)
            listBox.addView(card, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { setMargins(0, 6, 0, 6) })
        }
        val menus = PluginManager.mainMenus()
        if (menus.isEmpty()) {
            menuBox.addView(context.wText("暂无插件菜单", 13, W_DIM))
        }
        menus.forEach { item ->
            menuBox.addView(context.wButton("${item.pluginId} · ${item.label}") {
                runCatching { item.action() }.onFailure { Toast.makeText(context, "插件执行失败：${it.message}", Toast.LENGTH_SHORT).show() }
            })
        }
    }

    private fun showBallMenus() {
        val menus = PluginManager.ballMenus()
        if (menus.isEmpty()) {
            Toast.makeText(context, "暂无插件悬浮球菜单", Toast.LENGTH_SHORT).show()
            return
        }
        AlertDialog.Builder(context).setTitle("插件快捷菜单")
            .setItems(menus.map { it.label }.toTypedArray()) { _, index ->
                runCatching { menus[index].action() }
                    .onFailure { Toast.makeText(context, "插件执行失败：${it.message}", Toast.LENGTH_SHORT).show() }
            }.show()
    }

    companion object {
        const val REQUEST_INSTALL_PLUGIN = 1001
    }
}

fun showPluginScoreMenus(context: Context) {
    PluginManager.ensureLoaded()
    val menus = PluginManager.scoreMenus()
    if (menus.isEmpty()) {
        Toast.makeText(context, "暂无插件积分菜单", Toast.LENGTH_SHORT).show()
        return
    }
    AlertDialog.Builder(context).setTitle("插件 · 积分工具")
        .setItems(menus.map { it.label }.toTypedArray()) { _, index ->
            runCatching { menus[index].action() }
                .onFailure { Toast.makeText(context, "插件执行失败：${it.message}", Toast.LENGTH_SHORT).show() }
        }.show()
}
