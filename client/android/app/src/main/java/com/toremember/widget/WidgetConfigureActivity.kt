package com.toremember.widget

import android.app.Activity
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.RadioButton
import android.widget.TextView
import android.widget.Toast

/**
 * 新建小部件或编辑已有小部件时弹出的配置界面:输入"名称",以及"大/小/待"三个分类
 * 各自的 API URL 和浏览地址,外加"精大/精小"(Special_Picked_L / Special_Picked_S)
 * 两个精文件夹的 API URL 和浏览地址。顶部的单选按钮用于直接跳转到对应分类的浏览页面。
 * 提交后保存到 SharedPreferences,并立即触发一次小部件刷新。
 */
class WidgetConfigureActivity : Activity() {

    private var appWidgetId = AppWidgetManager.INVALID_APPWIDGET_ID

    /** 整数就显示成整数(如 "10"),否则保留小数(如 "10.5"),回填输入框时更好看。 */
    private fun formatNumber(value: Float): String =
        if (value == value.toInt().toFloat()) value.toInt().toString() else value.toString()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setResult(RESULT_CANCELED)
        setContentView(R.layout.activity_widget_configure)

        appWidgetId = intent?.extras?.getInt(
            AppWidgetManager.EXTRA_APPWIDGET_ID,
            AppWidgetManager.INVALID_APPWIDGET_ID
        ) ?: AppWidgetManager.INVALID_APPWIDGET_ID

        if (appWidgetId == AppWidgetManager.INVALID_APPWIDGET_ID) {
            finish()
            return
        }

        // 点击小部件会打开这里:顺手立即触发一次小部件刷新,不用等后台服务的下一分钟定时刷新。
        // 新建小部件时配置还没保存,不在此刷新。
        if (WidgetPrefs.getName(this, appWidgetId) != null) {
            ImageCountWidgetProvider.updateWidget(this, AppWidgetManager.getInstance(this), appWidgetId)
        }

        val editName = findViewById<EditText>(R.id.edit_name)
        val editUrlBig = findViewById<EditText>(R.id.edit_url_big)
        val editUrlSmall = findViewById<EditText>(R.id.edit_url_small)
        val editUrlTodo = findViewById<EditText>(R.id.edit_url_todo)
        val editBrowseBig = findViewById<EditText>(R.id.edit_browse_big)
        val editBrowseSmall = findViewById<EditText>(R.id.edit_browse_small)
        val editBrowseTodo = findViewById<EditText>(R.id.edit_browse_todo)
        val editUrlSpL = findViewById<EditText>(R.id.edit_url_sp_l)
        val editUrlSpS = findViewById<EditText>(R.id.edit_url_sp_s)
        val editBrowseSpL = findViewById<EditText>(R.id.edit_browse_sp_l)
        val editBrowseSpS = findViewById<EditText>(R.id.edit_browse_sp_s)
        val editTextSize = findViewById<EditText>(R.id.edit_text_size)
        val editLineSpacing = findViewById<EditText>(R.id.edit_line_spacing)

        val existingName = WidgetPrefs.getName(this, appWidgetId)
        val isEditing = existingName != null

        if (isEditing) {
            editName.setText(existingName)
            editUrlBig.setText(WidgetPrefs.getUrlBig(this, appWidgetId))
            editUrlSmall.setText(WidgetPrefs.getUrlSmall(this, appWidgetId))
            editUrlTodo.setText(WidgetPrefs.getUrlTodo(this, appWidgetId))
            editBrowseBig.setText(WidgetPrefs.getBrowseBig(this, appWidgetId))
            editBrowseSmall.setText(WidgetPrefs.getBrowseSmall(this, appWidgetId))
            editBrowseTodo.setText(WidgetPrefs.getBrowseTodo(this, appWidgetId))
            // 老版本保存的小部件还没有精大/精小这一项,回填默认地址,不用手动再填一遍。
            editUrlSpL.setText(
                WidgetPrefs.getUrlSpL(this, appWidgetId) ?: getString(R.string.example_url_sp_l)
            )
            editUrlSpS.setText(
                WidgetPrefs.getUrlSpS(this, appWidgetId) ?: getString(R.string.example_url_sp_s)
            )
            editBrowseSpL.setText(
                WidgetPrefs.getBrowseSpL(this, appWidgetId) ?: getString(R.string.example_browse_sp_l)
            )
            editBrowseSpS.setText(
                WidgetPrefs.getBrowseSpS(this, appWidgetId) ?: getString(R.string.example_browse_sp_s)
            )
            WidgetPrefs.getTextSize(this, appWidgetId)?.let { editTextSize.setText(formatNumber(it)) }
            WidgetPrefs.getLineSpacing(this, appWidgetId)?.let { editLineSpacing.setText(formatNumber(it)) }
            findViewById<TextView>(R.id.title_text).setText(R.string.edit_title)
            findViewById<Button>(R.id.btn_add).setText(R.string.btn_save)
        }

        findViewById<Button>(R.id.btn_cancel).setOnClickListener { finish() }

        val saveConfig = android.view.View.OnClickListener saveClicked@{
            val name = editName.text.toString().trim()
            val urlBig = editUrlBig.text.toString().trim()
            val urlSmall = editUrlSmall.text.toString().trim()
            val urlTodo = editUrlTodo.text.toString().trim()
            val browseBig = editBrowseBig.text.toString().trim()
            val browseSmall = editBrowseSmall.text.toString().trim()
            val browseTodo = editBrowseTodo.text.toString().trim()
            val urlSpL = editUrlSpL.text.toString().trim()
            val urlSpS = editUrlSpS.text.toString().trim()
            val browseSpL = editBrowseSpL.text.toString().trim()
            val browseSpS = editBrowseSpS.text.toString().trim()
            val textSizeInput = editTextSize.text.toString().trim()
            val lineSpacingInput = editLineSpacing.text.toString().trim()
            if (name.isEmpty()) {
                Toast.makeText(this, R.string.error_empty, Toast.LENGTH_SHORT).show()
                return@saveClicked
            }
            val textSize = textSizeInput.toFloatOrNull()
            val lineSpacing = lineSpacingInput.toFloatOrNull()
            if ((textSizeInput.isNotEmpty() && textSize == null) ||
                (lineSpacingInput.isNotEmpty() && lineSpacing == null)
            ) {
                Toast.makeText(this, R.string.error_invalid_number, Toast.LENGTH_SHORT).show()
                return@saveClicked
            }

            WidgetPrefs.save(
                this, appWidgetId, name,
                urlBig, urlSmall, urlTodo,
                browseBig, browseSmall, browseTodo,
                urlSpL, urlSpS, browseSpL, browseSpS,
                textSize, lineSpacing
            )

            val appWidgetManager = AppWidgetManager.getInstance(this)
            ImageCountWidgetProvider.updateWidget(this, appWidgetManager, appWidgetId)

            val resultValue = Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, appWidgetId)
            setResult(RESULT_OK, resultValue)

            if (isEditing) {
                // 编辑已有小部件时保存后不退出,留在当前界面,重新拉取各分类的图片数量。
                Toast.makeText(this, R.string.saved, Toast.LENGTH_SHORT).show()
                refreshBrowseCounts(currentUrls())
            } else {
                // 新建小部件必须 finish 并把 RESULT_OK 返回给桌面,系统才会把新小部件放到桌面上。
                finish()
            }
        }
        findViewById<Button>(R.id.btn_add).setOnClickListener(saveConfig)
        findViewById<Button>(R.id.btn_save_top).setOnClickListener(saveConfig)

        val openBrowse = { browseUrl: String, title: String ->
            if (browseUrl.isBlank()) {
                Toast.makeText(this, R.string.error_browse_empty, Toast.LENGTH_SHORT).show()
            } else {
                startActivity(Intent(this, GalleryActivity::class.java).apply {
                    putExtra(GalleryActivity.EXTRA_URL, browseUrl)
                    putExtra(GalleryActivity.EXTRA_TITLE, title)
                })
            }
        }

        findViewById<RadioButton>(R.id.radio_browse_big).setOnClickListener {
            openBrowse(editBrowseBig.text.toString().trim(), getString(R.string.row_label_big))
        }
        findViewById<RadioButton>(R.id.radio_browse_small).setOnClickListener {
            openBrowse(editBrowseSmall.text.toString().trim(), getString(R.string.row_label_small))
        }
        findViewById<RadioButton>(R.id.radio_browse_todo).setOnClickListener {
            openBrowse(editBrowseTodo.text.toString().trim(), getString(R.string.row_label_todo))
        }
        findViewById<RadioButton>(R.id.radio_browse_sp_l).setOnClickListener {
            openBrowse(editBrowseSpL.text.toString().trim(), getString(R.string.row_label_sp_l))
        }
        findViewById<RadioButton>(R.id.radio_browse_sp_s).setOnClickListener {
            openBrowse(editBrowseSpS.text.toString().trim(), getString(R.string.row_label_sp_s))
        }

        // 顶部浏览按钮上顺便显示各文件夹当前的图片数量(如 "大: 12"),
        // 数量统一从服务端的 /api/folders 一次拿全,拿不到就只显示分类名。
        refreshBrowseCounts(currentUrls())
    }

    /** 当前输入框里的浏览地址和 API 地址,用来推断服务端地址并拉取各分类数量。 */
    private fun currentUrls(): List<String> = listOf(
        R.id.edit_browse_big, R.id.edit_browse_small, R.id.edit_browse_todo,
        R.id.edit_browse_sp_l, R.id.edit_browse_sp_s, R.id.edit_url_big,
        R.id.edit_url_small, R.id.edit_url_todo, R.id.edit_url_sp_l,
        R.id.edit_url_sp_s
    ).map { findViewById<EditText>(it).text.toString().trim() }

    /** 顶部五个浏览按钮 —— 对应的服务端文件夹 key —— 不带数量时的名称。 */
    private val browseButtons = listOf(
        Triple(R.id.radio_browse_big, "Large_To_Remember", R.string.row_label_big),
        Triple(R.id.radio_browse_small, "Small_To_Remember", R.string.row_label_small),
        Triple(R.id.radio_browse_todo, "ToDo", R.string.row_label_todo),
        Triple(R.id.radio_browse_sp_l, "Special_Picked_L", R.string.row_label_sp_l),
        Triple(R.id.radio_browse_sp_s, "Special_Picked_S", R.string.row_label_sp_s),
    )

    private fun refreshBrowseCounts(urls: List<String>) {
        val baseUrl = urls.firstNotNullOfOrNull { if (it.isBlank()) null else ApiClient.serverBaseUrl(it) }
            ?: return
        Thread {
            val counts = ApiClient.fetchFolderCounts(baseUrl)
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                for ((buttonId, key, labelRes) in browseButtons) {
                    val button = findViewById<RadioButton>(buttonId)
                    val label = getString(labelRes)
                    val count = counts?.get(key)
                    button.text = if (count == null) {
                        label
                    } else {
                        getString(R.string.browse_label_with_count, label, count)
                    }
                }
            }
        }.start()
    }
}
