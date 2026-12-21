package com.toremember.watch

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.text.format.DateFormat
import android.widget.Button
import android.widget.TextView
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import java.util.Date

/**
 * 手表上的主界面:左列显示大/小/待数量,右列显示精大/精小数量,点"刷新"重新请求服务器。
 * 打开界面时会自动刷新一次,从设置页返回时也会再刷新。
 */
class MainActivity : Activity() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    private lateinit var countBig: TextView
    private lateinit var countSmall: TextView
    private lateinit var countTodo: TextView
    private lateinit var countSpL: TextView
    private lateinit var countSpS: TextView
    private lateinit var statusText: TextView
    private lateinit var refreshButton: Button

    private var refreshing = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        countBig = findViewById(R.id.count_big)
        countSmall = findViewById(R.id.count_small)
        countTodo = findViewById(R.id.count_todo)
        countSpL = findViewById(R.id.count_sp_l)
        countSpS = findViewById(R.id.count_sp_s)
        statusText = findViewById(R.id.status_text)
        refreshButton = findViewById(R.id.btn_refresh)

        refreshButton.setOnClickListener { refresh() }
        findViewById<TextView>(R.id.btn_settings).setOnClickListener {
            startActivity(Intent(this, SettingsActivity::class.java))
        }

        render(WatchPrefs.getCached(this), online = null)
    }

    override fun onResume() {
        super.onResume()
        refresh()
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private fun refresh() {
        if (refreshing) return
        refreshing = true
        refreshButton.isEnabled = false
        statusText.text = getString(R.string.refreshing)

        scope.launch {
            val result = WatchApi.fetchCountsAsync(WatchPrefs.getBaseUrl(this@MainActivity))
            if (isFinishing || isDestroyed) return@launch

            refreshing = false
            refreshButton.isEnabled = true
            if (result != null) {
                val now = System.currentTimeMillis()
                val cached = WatchPrefs.saveCounts(
                    this@MainActivity, result.big, result.small, result.todo,
                    result.spL, result.spS, now
                )
                // 小部件上的"距刷新"计时从这里归零
                WatchPrefs.markRefreshed(this@MainActivity, now)
                TodoTileService.requestUpdate(this@MainActivity)
                render(cached, online = true)
            } else {
                render(WatchPrefs.getCached(this@MainActivity), online = false)
            }
        }
    }

    private fun render(cached: CachedCounts?, online: Boolean?) {
        val unknown = getString(R.string.count_unknown)
        countBig.text = cached?.big?.toString() ?: unknown
        countSmall.text = cached?.small?.toString() ?: unknown
        countTodo.text = cached?.todo?.toString() ?: unknown
        countSpL.text = cached?.spL?.toString() ?: unknown
        countSpS.text = cached?.spS?.toString() ?: unknown

        statusText.text = when {
            // refresh() 已经把状态文字设成"刷新中…",这里不要覆盖
            refreshing -> getString(R.string.refreshing)
            cached == null && online == false -> getString(R.string.status_failed)
            cached == null -> getString(R.string.status_never)
            online == false -> getString(R.string.status_offline, formatTime(cached.updatedAt))
            else -> getString(R.string.status_updated, formatTime(cached.updatedAt))
        }
    }

    private fun formatTime(timeMillis: Long): String =
        DateFormat.getTimeFormat(this).format(Date(timeMillis))
}
