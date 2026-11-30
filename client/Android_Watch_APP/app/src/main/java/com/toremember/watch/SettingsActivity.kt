package com.toremember.watch

import android.app.Activity
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView

/** 修改服务器地址。保存后通知小部件重新拉一次数据。 */
class SettingsActivity : Activity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)

        val editUrl = findViewById<EditText>(R.id.edit_server_url)
        val status = findViewById<TextView>(R.id.settings_status)

        editUrl.setText(WatchPrefs.getBaseUrl(this))
        editUrl.setSelection(editUrl.text.length)

        findViewById<Button>(R.id.btn_save).setOnClickListener {
            val raw = editUrl.text.toString()
            if (raw.isBlank()) {
                status.text = getString(R.string.settings_invalid)
                return@setOnClickListener
            }
            WatchPrefs.saveBaseUrl(this, raw)
            editUrl.setText(WatchPrefs.getBaseUrl(this))
            editUrl.setSelection(editUrl.text.length)
            status.text = getString(R.string.settings_saved)
            TodoTileService.requestUpdate(this)
            editUrl.postDelayed({ if (!isFinishing) finish() }, 400)
        }

        findViewById<TextView>(R.id.btn_reset).setOnClickListener {
            editUrl.setText(WatchPrefs.DEFAULT_BASE_URL)
            editUrl.setSelection(editUrl.text.length)
            status.text = ""
        }
    }
}
