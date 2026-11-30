package com.toremember.watch

import android.app.Activity
import android.os.Bundle
import android.view.View
import android.widget.ProgressBar
import android.widget.TextView
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * 小部件上"刷新"按钮点下去后打开的小界面:
 * 拉一次服务器数据、写进缓存、让 Tile 重新绘制,然后自动关掉回到小部件。
 *
 * Wear OS 的 Tile 本身不能直接发起网络请求后再自己重绘(点击动作只能打开界面),
 * 所以用这个转瞬即逝的 Activity 来完成"点一下立即刷新"的交互。
 */
class RefreshActivity : Activity() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_refresh)

        val progress = findViewById<ProgressBar>(R.id.refresh_progress)
        val status = findViewById<TextView>(R.id.refresh_status)

        scope.launch {
            val result = WatchApi.fetchCountsAsync(
                WatchPrefs.getBaseUrl(this@RefreshActivity), timeoutMs = 4000
            )
            if (isFinishing || isDestroyed) return@launch

            if (result != null) {
                WatchPrefs.saveCounts(this@RefreshActivity, result.big, result.small, result.todo)
                status.text = getString(R.string.refreshed)
            } else {
                status.text = getString(R.string.refresh_failed)
            }
            progress.visibility = View.GONE
            TodoTileService.requestUpdate(this@RefreshActivity)

            delay(if (result != null) 600L else 1200L)
            if (!isFinishing) finish()
        }
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}
