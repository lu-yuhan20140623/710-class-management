package com.example.timetable

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.max
import kotlin.math.min

// ============================================================================
// 作业页：移动端布置作业，加密后同步到已绑定的电脑
// 电脑端不再提供布置入口，作业只由手机端 / 网页端布置
// ============================================================================

/** 选图结果回调：由 MainActivity 的 onActivityResult 转交。 */
object HomeworkPicker {
    const val REQ_IMAGES = 1002
    var onPicked: ((List<Uri>) -> Unit)? = null
}

private fun pcLabel(pc: BoundPc): String =
    if (pc.name.isNotBlank()) pc.name else pc.id.take(8)

private fun todayText(): String =
    SimpleDateFormat("yyyy-MM-dd", Locale.getDefault()).format(Date())

private fun uriToBase64(ctx: Context, uri: Uri): String? = runCatching {
    val bytes = ctx.contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return null
    if (bytes.size > 12 * 1024 * 1024) return null
    val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size) ?: return null
    val maxSide = 1024
    val scale = min(1f, maxSide.toFloat() / max(bitmap.width, bitmap.height).toFloat())
    val scaled = if (scale < 1f) {
        Bitmap.createScaledBitmap(
            bitmap, (bitmap.width * scale).toInt(), (bitmap.height * scale).toInt(), true
        )
    } else {
        bitmap
    }
    val out = ByteArrayOutputStream()
    scaled.compress(Bitmap.CompressFormat.JPEG, 60, out)
    Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
}.getOrNull()

internal fun buildHomeworkPage(ctx: Context): View {
    val scroll = ScrollView(ctx).apply {
        setBackgroundColor(Color.parseColor("#F5F6FA")); isFillViewport = true
    }
    val container = LinearLayout(ctx).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(ctx.dp2px(12), ctx.dp2px(12), ctx.dp2px(12), ctx.dp2px(12))
    }
    val card = makeCard(ctx)
    container.addView(card)

    fun title(text: String, size: Int, color: String = "#1B5E8C", bold: Boolean = true) =
        TextView(ctx).apply {
            this.text = text
            setTextColor(Color.parseColor(color))
            textSizeSp(size)
            if (bold) typeface = Typeface.DEFAULT_BOLD
            setPadding(ctx.dp2px(16), ctx.dp2px(12), ctx.dp2px(16), ctx.dp2px(2))
        }

    card.addView(title("布置作业", 18))
    card.addView(TextView(ctx).apply {
        text = "作业会加密同步到已绑定的电脑，晚辅结束后在电脑上弹出展示。"
        setTextColor(Color.parseColor("#707080")); textSizeSp(12)
        setPadding(ctx.dp2px(16), 0, ctx.dp2px(16), ctx.dp2px(8))
    })

    // ---- 布置目标 ----
    val targetRow = LinearLayout(ctx).apply {
        orientation = LinearLayout.HORIZONTAL
        setPadding(ctx.dp2px(16), ctx.dp2px(4), ctx.dp2px(16), ctx.dp2px(4))
    }
    val targetView = TextView(ctx).apply {
        setTextColor(Color.parseColor("#1A1A2E")); textSizeSp(13)
        layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
    }
    val switchBtn = Button(ctx).apply {
        text = "切换"; isAllCaps = false; textSizeSp(12)
        setOnClickListener {
            val pcs = ApiStore.pcs(ctx)
            if (pcs.isEmpty()) {
                Toast.makeText(ctx, "还没有绑定电脑，请先到「连接设置」绑定", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            val current = ApiStore.homeworkTarget(ctx)
            val index = pcs.indexOfFirst { it.id == current }.coerceAtLeast(0)
            val next = pcs[(index + 1) % pcs.size]
            ApiStore.setHomeworkTarget(ctx, next.id)
            targetView.text = "作业布置到：${pcLabel(next)}"
        }
    }
    targetRow.addView(targetView)
    targetRow.addView(switchBtn)
    card.addView(targetRow)

    fun refreshTarget() {
        val pcs = ApiStore.pcs(ctx)
        val targetId = ApiStore.homeworkTarget(ctx)
        val pc = pcs.firstOrNull { it.id == targetId }
        targetView.text = when {
            pc != null -> "作业布置到：${pcLabel(pc)}"
            pcs.isEmpty() -> "作业布置到：（未绑定电脑）"
            else -> "作业布置到：（请选择）"
        }
        switchBtn.isEnabled = pcs.isNotEmpty()
    }
    refreshTarget()

    // ---- 日期 / 科目 / 内容 ----
    fun field(hintText: String): EditText = EditText(ctx).apply {
        this.hint = hintText
        setSingleLine()
        setTextColor(Color.parseColor("#1A1A2E"))
        setPadding(ctx.dp2px(16), ctx.dp2px(8), ctx.dp2px(16), ctx.dp2px(8))
    }
    val eDate = field("日期").apply { setText(todayText()) }
    val eSubject = field("科目，如：数学")
    // 3.0.0：任课老师只能布置自己学科的作业（班主任不受限）
    val mySubject = ApiStore.classSubject(ctx)
    val subjectLocked = ApiStore.classRole(ctx) == "teacher" && mySubject.isNotBlank()
    if (subjectLocked) {
        eSubject.setText(mySubject)
        eSubject.isEnabled = false
    }
    val eContent = EditText(ctx).apply {
        hint = "作业内容（最多 2000 字）"
        setTextColor(Color.parseColor("#1A1A2E"))
        minLines = 4
        gravity = android.view.Gravity.TOP
        setPadding(ctx.dp2px(16), ctx.dp2px(8), ctx.dp2px(16), ctx.dp2px(8))
    }
    card.addView(title("日期", 12, "#707080", false))
    card.addView(eDate)
    card.addView(title("科目", 12, "#707080", false))
    card.addView(eSubject)
    if (subjectLocked) {
        card.addView(TextView(ctx).apply {
            text = "本账号只能布置「$mySubject」作业，需要调整请向班主任申请。"
            setTextColor(Color.parseColor("#707080")); textSizeSp(11)
            setPadding(ctx.dp2px(16), 0, ctx.dp2px(16), ctx.dp2px(4))
        })
    }
    card.addView(title("作业内容", 12, "#707080", false))
    card.addView(eContent)

    // ---- 图片 ----
    val picked = ArrayList<Uri>()
    val imageInfo = TextView(ctx).apply {
        text = "未选择图片（最多 4 张）"
        setTextColor(Color.parseColor("#707080")); textSizeSp(12)
        setPadding(ctx.dp2px(16), ctx.dp2px(4), ctx.dp2px(16), 0)
    }
    val pickBtn = Button(ctx).apply {
        text = "选择图片"; isAllCaps = false
        setOnClickListener {
            HomeworkPicker.onPicked = { uris ->
                picked.clear()
                picked.addAll(uris.take(4))
                imageInfo.text = if (picked.isEmpty()) "未选择图片（最多 4 张）"
                else "已选择 ${picked.size} 张图片"
            }
            val intent = Intent(Intent.ACTION_GET_CONTENT).apply {
                type = "image/*"
                putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
            }
            (ctx as? Activity)?.startActivityForResult(
                Intent.createChooser(intent, "选择作业图片"), HomeworkPicker.REQ_IMAGES
            )
        }
    }
    card.addView(pickBtn)
    card.addView(imageInfo)

    // ---- 提交 ----
    val status = TextView(ctx).apply {
        setTextColor(Color.parseColor("#707080")); textSizeSp(12)
        setPadding(ctx.dp2px(16), ctx.dp2px(6), ctx.dp2px(16), 0)
    }
    lateinit var doSubmit: () -> Unit
    val submitBtn = Button(ctx).apply {
        text = "布置作业"; isAllCaps = false
        setOnClickListener { doSubmit() }
    }
    card.addView(submitBtn)
    card.addView(status)
    card.addView(TextView(ctx).apply {
        text = "提示：作业需要先绑定电脑（电脑端「设置 → 手机绑定」输入手机 ID 发起，手机确认后生效）。"
        setTextColor(Color.parseColor("#9E9E9E")); textSizeSp(11)
        setPadding(ctx.dp2px(16), ctx.dp2px(6), ctx.dp2px(16), ctx.dp2px(12))
    })

    val handler = Handler(Looper.getMainLooper())

    doSubmit = submit@{
        val pcId = ApiStore.homeworkTarget(ctx)
        if (pcId.isBlank()) {
            Toast.makeText(ctx, "请先绑定电脑，再布置作业", Toast.LENGTH_SHORT).show()
            return@submit
        }
        val subject = if (subjectLocked) mySubject else eSubject.text.toString().trim()
        val content = eContent.text.toString().trim()
        if (content.isEmpty() && picked.isEmpty()) {
            Toast.makeText(ctx, "请填写作业内容或选择图片", Toast.LENGTH_SHORT).show()
            return@submit
        }
        if (content.length > 2000) {
            Toast.makeText(ctx, "作业内容不能超过 2000 字", Toast.LENGTH_SHORT).show()
            return@submit
        }
        submitBtn.isEnabled = false
        status.text = "正在提交…"
        val day = eDate.text.toString().trim().ifBlank { todayText() }
        val uris = ArrayList(picked)
        Thread({
            try {
                val images = JSONArray()
                var totalChars = 0
                uris.forEach { uri ->
                    val token = uriToBase64(ctx, uri) ?: return@forEach
                    // 云消息单条有大小限制：总量超过约 700KB 就不再追加
                    if (totalChars + token.length > 700_000) return@forEach
                    images.put(token)
                    totalChars += token.length
                }
                val item = JSONObject()
                    .put("date", day)
                    .put("subject", subject)
                    .put("content", content)
                    .put("images", images)
                    .put("author", "手机端")
                // 与电脑端约定：一个 action 里可以带多条作业
                val payload = JSONObject()
                    .put("ts", System.currentTimeMillis() / 1000)
                    .put("homework", JSONArray().put(item))
                ApiClient.sendHomework(ctx, pcId, payload)
                handler.post {
                    submitBtn.isEnabled = true
                    status.text = "✓ 已布置，稍后会同步到电脑"
                    eContent.setText("")
                    picked.clear()
                    imageInfo.text = "未选择图片（最多 4 张）"
                }
            } catch (e: Exception) {
                handler.post {
                    submitBtn.isEnabled = true
                    status.text = "✗ 布置失败：${e.message ?: "网络异常"}"
                }
            }
        }, "homework-send").apply { isDaemon = true; start() }
    }

    scroll.addView(container)
    return scroll
}
