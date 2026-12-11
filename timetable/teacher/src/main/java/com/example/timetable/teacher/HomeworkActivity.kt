package com.example.timetable.teacher

import android.app.Activity
import android.os.Bundle
import android.view.WindowManager

/** 全屏展示当天作业：可由后台服务自动拉起，也可从教师端「作业」页手动打开。 */
class HomeworkActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        DataStore.context = applicationContext
        window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN)
        setContentView(HomeworkOverlay.buildView(this))
    }

    override fun onBackPressed() {
        finish()
    }
}
