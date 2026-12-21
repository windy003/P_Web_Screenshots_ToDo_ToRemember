package com.toremember.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.SystemClock
import android.util.TypedValue
import android.widget.RemoteViews
import androidx.core.content.ContextCompat
import java.util.concurrent.Executors

/**
 * 显示"大/小/待"(左列)和"精大/精小"(右列)五个分类图片数量的小部件,点击后直接打开编辑设置界面。
 *
 * 系统自带的 updatePeriodMillis 最短只能设到 30 分钟(系统强制下限,设更短也没用),
 * 想做到每分钟刷新一次,靠 WidgetRefreshService 常驻的前台服务定时触发——这也是
 * 小部件底部要显示"距离上次刷新多久"的原因,让用户能看出数据是不是因为服务被系统
 * 意外杀掉而变得不够新鲜,而不是假装每分钟都精确刷新到。
 */
class ImageCountWidgetProvider : AppWidgetProvider() {

    companion object {
        private val executor = Executors.newCachedThreadPool()

        // 布局文件里原本写死的默认字号/行间距,用户没有在设置界面自定义时,继续用这一套,
        // 保证没配置过新参数的老小部件外观不变。
        private const val DEFAULT_NAME_TEXT_SIZE_SP = 12f
        private const val DEFAULT_ROW_TEXT_SIZE_SP = 10f
        private const val DEFAULT_SPACING_BIG_DP = 4f
        private const val DEFAULT_SPACING_SMALL_DP = 2f
        private const val DEFAULT_SPACING_TODO_DP = 2f
        private const val DEFAULT_SPACING_SP_L_DP = 4f
        private const val DEFAULT_SPACING_SP_S_DP = 2f
        private const val DEFAULT_SPACING_LAST_REFRESH_DP = 5f

        private fun dpToPx(context: Context, dp: Float): Int =
            TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, dp, context.resources.displayMetrics).toInt()

        /**
         * 字号:用户设置了自定义值就统一应用到所有文字行(标题/三行数量/刷新计时器);
         * 没设置就维持布局里原来的大小(标题 12sp,其余 10sp)。
         *
         * 行间距:同理,用户设置了就统一用这个值(单位 dp)当作每一行顶部的间距;
         * 没设置就沿用原来几行各自不同的默认间距(4/2/2/5dp),靠 paddingTop 实现,
         * 而不是布局里的 layout_marginTop,这样才能在两个方向(变大/变小)上都可调。
         */
        private fun applyTextSizeAndSpacing(context: Context, views: RemoteViews, appWidgetId: Int) {
            val customTextSize = WidgetPrefs.getTextSize(context, appWidgetId)
            val nameTextSize = customTextSize ?: DEFAULT_NAME_TEXT_SIZE_SP
            val rowTextSize = customTextSize ?: DEFAULT_ROW_TEXT_SIZE_SP
            views.setTextViewTextSize(R.id.widget_name, TypedValue.COMPLEX_UNIT_SP, nameTextSize)
            for (id in intArrayOf(
                R.id.widget_label_big, R.id.widget_count_big,
                R.id.widget_label_small, R.id.widget_count_small,
                R.id.widget_label_todo, R.id.widget_count_todo,
                R.id.widget_label_sp_l, R.id.widget_count_sp_l,
                R.id.widget_label_sp_s, R.id.widget_count_sp_s,
                R.id.widget_last_refresh
            )) {
                views.setTextViewTextSize(id, TypedValue.COMPLEX_UNIT_SP, rowTextSize)
            }

            val customSpacing = WidgetPrefs.getLineSpacing(context, appWidgetId)
            val spacingBig = dpToPx(context, customSpacing ?: DEFAULT_SPACING_BIG_DP)
            val spacingSmall = dpToPx(context, customSpacing ?: DEFAULT_SPACING_SMALL_DP)
            val spacingTodo = dpToPx(context, customSpacing ?: DEFAULT_SPACING_TODO_DP)
            val spacingSpL = dpToPx(context, customSpacing ?: DEFAULT_SPACING_SP_L_DP)
            val spacingSpS = dpToPx(context, customSpacing ?: DEFAULT_SPACING_SP_S_DP)
            val spacingLastRefresh = dpToPx(context, customSpacing ?: DEFAULT_SPACING_LAST_REFRESH_DP)
            views.setViewPadding(R.id.widget_row_big, 0, spacingBig, 0, 0)
            views.setViewPadding(R.id.widget_row_small, 0, spacingSmall, 0, 0)
            views.setViewPadding(R.id.widget_row_todo, 0, spacingTodo, 0, 0)
            views.setViewPadding(R.id.widget_row_sp_l, 0, spacingSpL, 0, 0)
            views.setViewPadding(R.id.widget_row_sp_s, 0, spacingSpS, 0, 0)
            views.setViewPadding(R.id.widget_last_refresh, 0, spacingLastRefresh, 0, 0)
        }

        /**
         * 重装/更新 App 后,旧进程被杀、前台刷新服务并不会自己回来(除非系统恰好再发一次
         * APPWIDGET_UPDATE),所以 App 启动和收到 MY_PACKAGE_REPLACED 时要主动把它拉起来。
         */
        fun startRefreshService(context: Context) {
            ContextCompat.startForegroundService(context, Intent(context, WidgetRefreshService::class.java))
        }

        private fun stopRefreshService(context: Context) {
            context.stopService(Intent(context, WidgetRefreshService::class.java))
        }

        fun updateAllWidgets(context: Context) {
            val appWidgetManager = AppWidgetManager.getInstance(context)
            val ids = appWidgetManager.getAppWidgetIds(ComponentName(context, ImageCountWidgetProvider::class.java))
            for (appWidgetId in ids) {
                updateWidget(context, appWidgetManager, appWidgetId)
            }
        }

        /** 第二个返回值表示这一行是不是真的刷新成功了(而不是留空/请求失败)。 */
        private fun fetchRowText(context: Context, url: String?): Pair<String, Boolean> {
            if (url.isNullOrBlank()) {
                return context.getString(R.string.widget_row_empty) to false
            }
            val result = ApiClient.fetchFolderInfo(url)
            return if (result != null) {
                result.count to true
            } else {
                context.getString(R.string.widget_load_failed) to false
            }
        }

        private fun applyRows(
            context: Context,
            views: RemoteViews,
            big: String,
            small: String,
            todo: String,
            spL: String,
            spS: String
        ) {
            // 名称(蓝色)和数值(红色)是两个独立的 TextView,分别设置
            views.setTextViewText(
                R.id.widget_label_big,
                context.getString(R.string.row_label_big) + ":"
            )
            views.setTextViewText(R.id.widget_count_big, big)
            views.setTextViewText(
                R.id.widget_label_small,
                context.getString(R.string.row_label_small) + ":"
            )
            views.setTextViewText(R.id.widget_count_small, small)
            views.setTextViewText(
                R.id.widget_label_todo,
                context.getString(R.string.row_label_todo) + ":"
            )
            views.setTextViewText(R.id.widget_count_todo, todo)
            views.setTextViewText(
                R.id.widget_label_sp_l,
                context.getString(R.string.row_label_sp_l) + ":"
            )
            views.setTextViewText(R.id.widget_count_sp_l, spL)
            views.setTextViewText(
                R.id.widget_label_sp_s,
                context.getString(R.string.row_label_sp_s) + ":"
            )
            views.setTextViewText(R.id.widget_count_sp_s, spS)
        }

        /**
         * 精大/精小的 API 地址:新版本在设置界面里有单独输入框,用保存的值(哪怕是空的,也代表
         * 用户明确不想显示这一行);老版本小部件里没有这个字段(getter 返回 null),就按约定的
         * 服务端路径 /api/folders/<key>/count 从已有的浏览地址/API 地址里推出同一个服务器地址,
         * 这样覆盖安装后旧小部件不用重新配置也能直接显示精大/精小。
         */
        private fun resolvePickedUrl(
            key: String,
            storedUrl: String?,
            browseUrl: String?,
            fallbackUrls: List<String?>
        ): String {
            if (storedUrl != null) return storedUrl
            val sampleUrl = listOf(browseUrl).plus(fallbackUrls).firstOrNull { !it.isNullOrBlank() }
            val baseUrl = sampleUrl?.let { ApiClient.serverBaseUrl(it) } ?: return ""
            return "$baseUrl/api/folders/$key/count"
        }

        /**
         * 用 Chronometer 而不是普通文字:Chronometer 一旦设好 base 并 start,
         * 是由系统/桌面自己按秒重绘的,不需要我们的进程一直醒着去更新它,
         * 显示出来就是"距离上次刷新"那个数字自己一直在跳(H:MM:SS)。
         *
         * Chronometer.base 要求是 SystemClock.elapsedRealtime() 时间基准的值,
         * 但我们持久化存的 lastRefreshedAt 是墙上时钟(System.currentTimeMillis()),
         * 这样重启手机后这个时间戳依然有意义。所以每次真正推送 RemoteViews 时,
         * 都用"现在的 elapsedRealtime() 减去已经过去的时长"现算一个等效 base。
         */
        private fun applyLastRefreshChronometer(context: Context, views: RemoteViews, appWidgetId: Int) {
            val lastRefreshedAt = WidgetPrefs.getLastRefreshedAt(context, appWidgetId)
            if (lastRefreshedAt <= 0L) {
                views.setChronometer(R.id.widget_last_refresh, SystemClock.elapsedRealtime(), null, false)
                return
            }
            val elapsedSinceRefresh = System.currentTimeMillis() - lastRefreshedAt
            val base = SystemClock.elapsedRealtime() - elapsedSinceRefresh
            views.setChronometer(R.id.widget_last_refresh, base, null, true)
        }

        fun updateWidget(context: Context, appWidgetManager: AppWidgetManager, appWidgetId: Int) {
            val name = WidgetPrefs.getName(context, appWidgetId) ?: context.getString(R.string.app_name)
            val urlBig = WidgetPrefs.getUrlBig(context, appWidgetId)
            val urlSmall = WidgetPrefs.getUrlSmall(context, appWidgetId)
            val urlTodo = WidgetPrefs.getUrlTodo(context, appWidgetId)
            val browseBig = WidgetPrefs.getBrowseBig(context, appWidgetId)
            val browseSmall = WidgetPrefs.getBrowseSmall(context, appWidgetId)
            val browseTodo = WidgetPrefs.getBrowseTodo(context, appWidgetId)
            val browseSpL = WidgetPrefs.getBrowseSpL(context, appWidgetId)
            val browseSpS = WidgetPrefs.getBrowseSpS(context, appWidgetId)
            val fallbackUrls = listOf(urlBig, urlSmall, urlTodo, browseBig, browseSmall, browseTodo)
            val urlSpL = resolvePickedUrl(
                "Special_Picked_L",
                WidgetPrefs.getUrlSpL(context, appWidgetId), browseSpL, fallbackUrls
            )
            val urlSpS = resolvePickedUrl(
                "Special_Picked_S",
                WidgetPrefs.getUrlSpS(context, appWidgetId), browseSpS, fallbackUrls
            )

            val editIntent = Intent(context, WidgetConfigureActivity::class.java).apply {
                putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, appWidgetId)
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            val editPendingIntent = PendingIntent.getActivity(
                context,
                appWidgetId,
                editIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )

            val loadingText = context.getString(R.string.widget_loading)
            val loadingViews = RemoteViews(context.packageName, R.layout.widget_image_count)
            loadingViews.setTextViewText(R.id.widget_name, name)
            applyTextSizeAndSpacing(context, loadingViews, appWidgetId)
            applyRows(
                context,
                loadingViews,
                if (urlBig.isNullOrBlank()) context.getString(R.string.widget_row_empty) else loadingText,
                if (urlSmall.isNullOrBlank()) context.getString(R.string.widget_row_empty) else loadingText,
                if (urlTodo.isNullOrBlank()) context.getString(R.string.widget_row_empty) else loadingText,
                if (urlSpL.isNullOrBlank()) context.getString(R.string.widget_row_empty) else loadingText,
                if (urlSpS.isNullOrBlank()) context.getString(R.string.widget_row_empty) else loadingText
            )
            // 加载中先照旧显示上一次成功刷新时间起继续计时,别让这一栏在刷新期间空掉/闪烁。
            applyLastRefreshChronometer(context, loadingViews, appWidgetId)
            loadingViews.setOnClickPendingIntent(R.id.widget_root, editPendingIntent)
            appWidgetManager.updateAppWidget(appWidgetId, loadingViews)

            if (urlBig.isNullOrBlank() && urlSmall.isNullOrBlank() && urlTodo.isNullOrBlank() &&
                urlSpL.isNullOrBlank() && urlSpS.isNullOrBlank()
            ) {
                return
            }

            executor.execute {
                val (bigText, bigOk) = fetchRowText(context, urlBig)
                val (smallText, smallOk) = fetchRowText(context, urlSmall)
                val (todoText, todoOk) = fetchRowText(context, urlTodo)
                val (spLText, spLOk) = fetchRowText(context, urlSpL)
                val (spSText, spSOk) = fetchRowText(context, urlSpS)

                // 只有真的成功拿到新数据,才把"距离上次刷新"的计时器清零重记;
                // 全部请求都失败的话不能假装刷新过,得让计时器继续走,让用户能看出
                // 数据其实已经卡了多久没更新,而不是每次重试失败也在悄悄"归零"。
                if (bigOk || smallOk || todoOk || spLOk || spSOk) {
                    WidgetPrefs.setLastRefreshedAt(context, appWidgetId, System.currentTimeMillis())
                }

                val views = RemoteViews(context.packageName, R.layout.widget_image_count)
                views.setTextViewText(R.id.widget_name, name)
                applyTextSizeAndSpacing(context, views, appWidgetId)
                applyRows(context, views, bigText, smallText, todoText, spLText, spSText)
                applyLastRefreshChronometer(context, views, appWidgetId)
                views.setOnClickPendingIntent(R.id.widget_root, editPendingIntent)

                appWidgetManager.updateAppWidget(appWidgetId, views)
            }
        }
    }

    override fun onUpdate(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetIds: IntArray
    ) {
        for (appWidgetId in appWidgetIds) {
            updateWidget(context, appWidgetManager, appWidgetId)
        }
        // 系统每次调用 onUpdate(新加图标、每 30 分钟一次的兜底刷新……)都顺手确认一下
        // 刷新服务还活着,防止它被系统杀掉后就再也不会自己恢复。
        startRefreshService(context)
    }

    override fun onEnabled(context: Context) {
        super.onEnabled(context)
        startRefreshService(context)
    }

    override fun onDisabled(context: Context) {
        super.onDisabled(context)
        stopRefreshService(context)
    }

    override fun onDeleted(context: Context, appWidgetIds: IntArray) {
        for (appWidgetId in appWidgetIds) {
            WidgetPrefs.remove(context, appWidgetId)
        }
    }
}
