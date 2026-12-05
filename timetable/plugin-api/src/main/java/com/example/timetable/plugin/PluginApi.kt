package com.example.timetable.plugin

import android.content.Context

const val PLUGIN_API_VERSION = 1

data class PluginInfo(
    val id: String,
    val name: String,
    val version: String = "1.0.0",
    val apiVersion: Int = 1,
    val description: String = "",
    val author: String = "",
    val requires: List<String> = emptyList(),
    val priority: Int = 100,
)

interface TeacherPlugin {
    val info: PluginInfo
    fun register(context: PluginContext)
}

interface PluginContext {
    val androidContext: Context
    val data: PluginData
    val settings: PluginSettings
    val ui: PluginUi
    val ball: PluginBall
    val events: PluginEvents
}

interface PluginData {
    fun loadStudents(): MutableMap<String, Any?>
    fun saveStudents(data: Map<String, Any?>)
    fun loadGroups(): MutableMap<String, Any?>
    fun saveGroups(data: Map<String, Any?>)
    fun loadHygiene(): MutableMap<String, Any?>
    fun saveHygiene(data: Map<String, Any?>)
    fun classNames(): List<String>
    fun studentRows(className: String): List<Map<String, Any?>>
    fun addPoint(className: String, sids: List<String>, reason: String, delta: Int): Int
}

interface PluginSettings {
    fun get(key: String, default: String = ""): String
    fun set(key: String, value: String)
}

interface PluginUi {
    fun addMainMenu(label: String, order: Int = 100, action: () -> Unit)
    fun addScoreMenu(label: String, order: Int = 100, action: () -> Unit)
}

interface PluginBall {
    fun addMenu(label: String, order: Int = 100, action: () -> Unit)
}

interface PluginEvents {
    fun on(event: String, callback: (Map<String, Any?>) -> Unit)
    fun emit(event: String, payload: Map<String, Any?> = emptyMap())
}
