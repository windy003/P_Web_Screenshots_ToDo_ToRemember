package com.toremember.widget

import android.content.Context

/** 保存每个小部件(按 appWidgetId 区分)的名称,以及"大/小/待"三个分类各自的 API URL 和浏览地址,还有"精大/精小"两个精文件夹的 API URL 和浏览地址。 */
object WidgetPrefs {
    private const val PREFS_NAME = "widget_prefs"

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun save(
        context: Context,
        appWidgetId: Int,
        name: String,
        urlBig: String,
        urlSmall: String,
        urlTodo: String,
        browseBig: String,
        browseSmall: String,
        browseTodo: String,
        urlSpL: String,
        urlSpS: String,
        browseSpL: String,
        browseSpS: String,
        textSizeSp: Float?,
        lineSpacingDp: Float?
    ) {
        val editor = prefs(context).edit()
            .putString("name_$appWidgetId", name)
            .putString("url_big_$appWidgetId", urlBig)
            .putString("url_small_$appWidgetId", urlSmall)
            .putString("url_todo_$appWidgetId", urlTodo)
            .putString("browse_big_$appWidgetId", browseBig)
            .putString("browse_small_$appWidgetId", browseSmall)
            .putString("browse_todo_$appWidgetId", browseTodo)
            .putString("url_sp_l_$appWidgetId", urlSpL)
            .putString("url_sp_s_$appWidgetId", urlSpS)
            .putString("browse_sp_l_$appWidgetId", browseSpL)
            .putString("browse_sp_s_$appWidgetId", browseSpS)
        if (textSizeSp != null) {
            editor.putFloat("text_size_$appWidgetId", textSizeSp)
        } else {
            editor.remove("text_size_$appWidgetId")
        }
        if (lineSpacingDp != null) {
            editor.putFloat("line_spacing_$appWidgetId", lineSpacingDp)
        } else {
            editor.remove("line_spacing_$appWidgetId")
        }
        editor.apply()
    }

    fun getName(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("name_$appWidgetId", null)

    fun getUrlBig(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("url_big_$appWidgetId", null)

    fun getUrlSmall(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("url_small_$appWidgetId", null)

    fun getUrlTodo(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("url_todo_$appWidgetId", null)

    fun getBrowseBig(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("browse_big_$appWidgetId", null)

    fun getBrowseSmall(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("browse_small_$appWidgetId", null)

    fun getBrowseTodo(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("browse_todo_$appWidgetId", null)

    fun getUrlSpL(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("url_sp_l_$appWidgetId", null)

    fun getUrlSpS(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("url_sp_s_$appWidgetId", null)

    fun getBrowseSpL(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("browse_sp_l_$appWidgetId", null)

    fun getBrowseSpS(context: Context, appWidgetId: Int): String? =
        prefs(context).getString("browse_sp_s_$appWidgetId", null)

    /** 用户自定义的字号(单位 sp),返回 null 表示没设置过,沿用布局里写死的默认字号。 */
    fun getTextSize(context: Context, appWidgetId: Int): Float? {
        val value = prefs(context).getFloat("text_size_$appWidgetId", -1f)
        return if (value <= 0f) null else value
    }

    /** 用户自定义的行间距(单位 dp),返回 null 表示没设置过,沿用默认间距。 */
    fun getLineSpacing(context: Context, appWidgetId: Int): Float? {
        val value = prefs(context).getFloat("line_spacing_$appWidgetId", -1f)
        return if (value < 0f) null else value
    }

    /** 记录这个小部件最近一次刷新(尝试拉取数据)的时间,用来在小部件底部显示"多久之前更新的"。 */
    fun setLastRefreshedAt(context: Context, appWidgetId: Int, timeMillis: Long) {
        prefs(context).edit().putLong("last_refreshed_$appWidgetId", timeMillis).apply()
    }

    /** 返回 0 表示从来没有成功刷新过。 */
    fun getLastRefreshedAt(context: Context, appWidgetId: Int): Long =
        prefs(context).getLong("last_refreshed_$appWidgetId", 0L)

    fun remove(context: Context, appWidgetId: Int) {
        prefs(context).edit()
            .remove("name_$appWidgetId")
            .remove("url_big_$appWidgetId")
            .remove("url_small_$appWidgetId")
            .remove("url_todo_$appWidgetId")
            .remove("browse_big_$appWidgetId")
            .remove("browse_small_$appWidgetId")
            .remove("browse_todo_$appWidgetId")
            .remove("url_sp_l_$appWidgetId")
            .remove("url_sp_s_$appWidgetId")
            .remove("browse_sp_l_$appWidgetId")
            .remove("browse_sp_s_$appWidgetId")
            .remove("text_size_$appWidgetId")
            .remove("line_spacing_$appWidgetId")
            .remove("last_refreshed_$appWidgetId")
            .apply()
    }
}
