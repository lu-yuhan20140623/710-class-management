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
        row.addView(context.wButton("从文件安装") {
            val intent = Intent(Intent.ACTION_GET_CONTENT).apply { type = "*/*" }
            runCatching { activity.startActivityForResult(intent, REQUEST_INSTALL_PLUGIN) }
                .onFailure { Toast.makeText(context, "无法打开文件选择器：${it.message}", Toast.LENGTH_SHORT).show() }
        }, ww(1f))
        row.addView(context.wButton("从网址安装") { installFromUrl() }, ww(1f))
        row.addView(context.wButton("插件市场") { showMarket() }, ww(1f))
        header.addView(row)
        val row2 = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        row2.addView(context.wButton("重新加载") { PluginManager.reload(); refresh() }, ww(1f))
        row2.addView(context.wButton("插件快捷菜单") { showBallMenus() }, ww(1f))
        header.addView(row2)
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

    private fun installFromUrl() {
        val input = context.wEdit("插件地址 https://...")
        AlertDialog.Builder(context).setTitle("从网址安装插件")
            .setMessage("支持 .apk / .dex，或包含它们的 .zip；Windows Python 插件不能在 Android 运行。")
            .setView(input)
            .setPositiveButton("下载并安装") { _, _ ->
                val url = input.text.toString().trim()
                if (url.isBlank()) Toast.makeText(context, "请填写插件地址", Toast.LENGTH_SHORT).show()
                else PluginManager.installFromUrl(context, url) { ok, message ->
                    Toast.makeText(context, message, Toast.LENGTH_LONG).show()
                    if (ok) refresh()
                }
            }
            .setNegativeButton("取消", null).show()
    }

    private fun showMarket() {
        Toast.makeText(context, "正在读取插件市场…", Toast.LENGTH_SHORT).show()
        PluginManager.loadMarket(context) { items, error ->
            if (error != null) {
                Toast.makeText(context, "插件市场读取失败：$error", Toast.LENGTH_LONG).show()
                return@loadMarket
            }
            if (items.isEmpty()) {
                Toast.makeText(context, "插件市场暂无插件", Toast.LENGTH_SHORT).show()
                return@loadMarket
            }
            val installed = PluginManager.plugins().map { it.info.id }.toSet()
            val labels = items.map { item ->
                val reason = PluginManager.incompatibility(item)
                val state = when {
                    installed.contains(item.str("id")) -> "已安装"
                    reason.isBlank() -> "可安装"
                    else -> reason
                }
                "${item.str("name")} v${item.str("version")} · $state"
            }.toTypedArray()
            AlertDialog.Builder(context).setTitle("插件市场 · Android")
                .setItems(labels) { _, index -> showMarketItem(items[index], installed.contains(items[index].str("id"))) }
                .setNeutralButton("设置市场地址") { _, _ -> editMarketUrl() }
                .setNegativeButton("关闭", null).show()
        }
    }

    private fun showMarketItem(item: Map<String, Any?>, installed: Boolean) {
        val reason = PluginManager.incompatibility(item)
        val message = buildString {
            append(item.str("name")).append(" v").append(item.str("version")).append('\n')
            append(item.str("description")).append("\n\n")
            append("作者：").append(item.str("author").ifBlank { "未填写" }).append('\n')
            append("兼容性：").append(if (reason.isBlank()) "可安装" else reason)
        }
        val builder = AlertDialog.Builder(context).setTitle("插件详情").setMessage(message)
        if (reason.isBlank()) {
            builder.setPositiveButton(if (installed) "重新安装" else "安装") { _, _ ->
                val address = PluginManager.packageUrl(PluginManager.marketUrl(context), item)
                PluginManager.installFromUrl(context, address, item.str("sha256")) { ok, msg ->
                    Toast.makeText(context, msg, Toast.LENGTH_LONG).show()
                    if (ok) refresh()
                }
            }
        }
        builder.setNegativeButton("关闭", null).show()
    }

    private fun editMarketUrl() {
        val input = context.wEdit("插件市场地址", PluginManager.marketUrl(context))
        AlertDialog.Builder(context).setTitle("插件市场地址")
            .setView(input)
            .setPositiveButton("保存") { _, _ ->
                PluginManager.setMarketUrl(context, input.text.toString().trim())
                Toast.makeText(context, "已保存插件市场地址", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("取消", null).show()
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
