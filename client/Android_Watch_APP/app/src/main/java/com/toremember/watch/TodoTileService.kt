package com.toremember.watch

import android.content.Context
import android.text.format.DateFormat
import android.util.Log
import androidx.concurrent.futures.CallbackToFutureAdapter
import androidx.wear.protolayout.ActionBuilders
import androidx.wear.protolayout.ColorBuilders
import androidx.wear.protolayout.DimensionBuilders
import androidx.wear.protolayout.LayoutElementBuilders
import androidx.wear.protolayout.LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER
import androidx.wear.protolayout.LayoutElementBuilders.TEXT_ALIGN_CENTER
import androidx.wear.protolayout.LayoutElementBuilders.VERTICAL_ALIGN_CENTER
import androidx.wear.protolayout.ModifiersBuilders
import androidx.wear.protolayout.ResourceBuilders
import androidx.wear.protolayout.TimelineBuilders
import androidx.wear.protolayout.TypeBuilders
import androidx.wear.protolayout.expression.DynamicBuilders
import androidx.wear.tiles.EventBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.TileBuilders
import androidx.wear.tiles.TileService
import com.google.common.util.concurrent.ListenableFuture
import java.text.DateFormatSymbols
import java.text.SimpleDateFormat
import java.time.ZoneId
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 手表上的"小组件"(Wear OS Tile):显示大/小/待三个数量,下方一个"刷新"按钮。
 *
 * 重要:onTileRequest 必须尽快返回,否则系统会等不及、显示一片空白/全黑。
 * 所以这里**不在绘制时等待网络**:直接用本地缓存画出来,再后台异步拉数据,
 * 拉到新数据后调用 requestUpdate 让系统重画一次。
 *
 * - "刷新"按钮打开 RefreshActivity 完成请求(点击动作只能打开界面),
 *   然后让它重新绘制这个 Tile。
 * - 点数量区域打开完整的应用界面。
 */
class TodoTileService : TileService() {

    companion object {
        private const val TAG = "TodoTileService"
        private const val FRESHNESS_INTERVAL_MS = 60_000L
        private const val STALE_AFTER_MS = 60_000L
        private const val FETCH_TIMEOUT_MS = 3000
        private const val RESOURCES_VERSION = "1"

        private const val COLOR_TEXT = 0xFFFFFFFF.toInt()
        private const val COLOR_TEXT_SECONDARY = 0xB3FFFFFF.toInt()
        private const val COLOR_ACCENT = 0xFF3D7EBF.toInt()

        private val executor = Executors.newSingleThreadExecutor()
        private val refreshing = AtomicBoolean(false)

        /** 让系统重新绘制 Tile(应用内刷新成功后调用)。 */
        fun requestUpdate(context: Context) {
            try {
                TileService.getUpdater(context.applicationContext)
                    .requestUpdate(TodoTileService::class.java)
            } catch (t: Throwable) {
                // 小部件没有处于激活状态时可能抛异常,忽略即可
            }
        }

        /**
         * 后台拉一次服务器数据。成功就写入缓存并让 Tile 重画;
         * 失败什么都不做(继续显示上一次的缓存)。
         * 同一时间只允许一个请求在跑。
         */
        fun refreshInBackground(context: Context) {
            if (!refreshing.compareAndSet(false, true)) return
            val appContext = context.applicationContext
            executor.execute {
                try {
                    val fresh = WatchApi.fetchCounts(
                        WatchPrefs.getBaseUrl(appContext), FETCH_TIMEOUT_MS
                    )
                    if (fresh != null) {
                        WatchPrefs.saveCounts(
                            appContext, fresh.big, fresh.small, fresh.todo
                        )
                        requestUpdate(appContext)
                    } else {
                        Log.w(TAG, "刷新失败:无法从服务器获取数量")
                    }
                } catch (t: Throwable) {
                    // 网络/解析异常:保持缓存,不打扰用户
                    Log.w(TAG, "刷新失败", t)
                } finally {
                    refreshing.set(false)
                }
            }
        }
    }

    override fun onTileRequest(
        requestParams: RequestBuilders.TileRequest
    ): ListenableFuture<TileBuilders.Tile> {
        val appContext = applicationContext
        val cached = WatchPrefs.getCached(appContext)

        // 没有缓存或缓存太旧时,后台更新;但不等它,先用缓存立刻绘制
        if (cached == null ||
            System.currentTimeMillis() - cached.updatedAt > STALE_AFTER_MS
        ) {
            refreshInBackground(appContext)
        }

        val tile = buildTileSafely(appContext)
        return CallbackToFutureAdapter.getFuture { completer ->
            completer.set(tile)
            "todo-tile-request"
        }
    }

    /**
     * Tile 声明了 resourcesVersion,系统就会来要一次资源。
     * 不实现这个方法时,androidx.wear.tiles 默认返回的是失败的 Future
     * (UnsupportedOperationException),部分手表(例如 One UI Watch)收到失败后
     * 就渲染不出内容,表现为一片黑。这里返回一个版本号匹配的空资源即可。
     */
    override fun onTileResourcesRequest(
        requestParams: RequestBuilders.ResourcesRequest
    ): ListenableFuture<ResourceBuilders.Resources> {
        val resources = ResourceBuilders.Resources.Builder()
            .setVersion(RESOURCES_VERSION)
            .build()
        return CallbackToFutureAdapter.getFuture { completer ->
            completer.set(resources)
            "todo-tile-resources"
        }
    }

    /** 每次划到这个小部件时,如果数据已经比较旧就后台刷新。 */
    override fun onTileEnterEvent(event: EventBuilders.TileEnterEvent) {
        val cached = WatchPrefs.getCached(this)
        if (cached == null ||
            System.currentTimeMillis() - cached.updatedAt > STALE_AFTER_MS
        ) {
            refreshInBackground(this)
        }
    }

    /** 即使布局构建出现意外,也要返回一个能显示的 Tile,绝不让系统显示空白。 */
    private fun buildTileSafely(context: Context): TileBuilders.Tile {
        val cached = WatchPrefs.getCached(context)
        return try {
            buildTile(context, cached)
        } catch (t: Throwable) {
            Log.e(TAG, "构建 Tile 布局失败,改用兜底布局", t)
            buildFallbackTile(context)
        }
    }

    private fun buildFallbackTile(context: Context): TileBuilders.Tile {
        val root = text(context.getString(R.string.status_never), 12f, COLOR_TEXT)
        return wrapTile(context, root)
    }

    private fun buildTile(context: Context, cached: CachedCounts?): TileBuilders.Tile {
        return wrapTile(context, buildRoot(context, cached))
    }

    private fun wrapTile(
        context: Context,
        root: LayoutElementBuilders.LayoutElement,
    ): TileBuilders.Tile {
        val layout = LayoutElementBuilders.Layout.Builder()
            .setRoot(root)
            .build()
        val entry = TimelineBuilders.TimelineEntry.Builder()
            .setLayout(layout)
            .build()
        val timeline = TimelineBuilders.Timeline.Builder()
            .addTimelineEntry(entry)
            .build()

        return TileBuilders.Tile.Builder()
            .setResourcesVersion(RESOURCES_VERSION)
            .setTileTimeline(timeline)
            .setFreshnessIntervalMillis(FRESHNESS_INTERVAL_MS)
            .build()
    }

    private fun buildRoot(
        context: Context,
        cached: CachedCounts?,
    ): LayoutElementBuilders.LayoutElement {
        val unknown = context.getString(R.string.count_unknown)

        val countsRow = LayoutElementBuilders.Row.Builder()
            .setWidth(DimensionBuilders.expand())
            .setVerticalAlignment(VERTICAL_ALIGN_CENTER)
            .addContent(
                countColumn(
                    context.getString(R.string.label_big),
                    cached?.big?.toString() ?: unknown,
                )
            )
            .addContent(
                countColumn(
                    context.getString(R.string.label_small),
                    cached?.small?.toString() ?: unknown,
                )
            )
            .addContent(
                countColumn(
                    context.getString(R.string.label_todo),
                    cached?.todo?.toString() ?: unknown,
                )
            )
            .build()

        val refreshButton = LayoutElementBuilders.Box.Builder()
            .setModifiers(
                ModifiersBuilders.Modifiers.Builder()
                    .setClickable(
                        ModifiersBuilders.Clickable.Builder()
                            .setId("refresh")
                            .setOnClick(launchAction(context, RefreshActivity::class.java))
                            .setMinimumClickableHeight(DimensionBuilders.dp(40f))
                            .build()
                    )
                    .setBackground(
                        ModifiersBuilders.Background.Builder()
                            .setColor(ColorBuilders.argb(COLOR_ACCENT))
                            .setCorner(
                                ModifiersBuilders.Corner.Builder()
                                    .setRadius(DimensionBuilders.dp(18f))
                                    .build()
                            )
                            .build()
                    )
                    .setPadding(
                        ModifiersBuilders.Padding.Builder()
                            .setStart(DimensionBuilders.dp(22f))
                            .setEnd(DimensionBuilders.dp(22f))
                            .setTop(DimensionBuilders.dp(8f))
                            .setBottom(DimensionBuilders.dp(8f))
                            .build()
                    )
                    .build()
            )
            .addContent(
                text(context.getString(R.string.tile_refresh), 14f, COLOR_TEXT, bold = true)
            )
            .build()

        val column = LayoutElementBuilders.Column.Builder()
            .setWidth(DimensionBuilders.expand())
            .setHorizontalAlignment(HORIZONTAL_ALIGN_CENTER)
            .addContent(countsRow)
            .addContent(spacer(4f))
            .addContent(refreshButton)
            .addContent(spacer(4f))
            .addContent(footerText(context, cached))
            .addContent(spacer(2f))
            .addContent(clockRow(context))
            .build()

        return LayoutElementBuilders.Box.Builder()
            .setWidth(DimensionBuilders.expand())
            .setHeight(DimensionBuilders.expand())
            .setHorizontalAlignment(HORIZONTAL_ALIGN_CENTER)
            .setVerticalAlignment(VERTICAL_ALIGN_CENTER)
            .setModifiers(
                ModifiersBuilders.Modifiers.Builder()
                    .setClickable(
                        ModifiersBuilders.Clickable.Builder()
                            .setId("open_app")
                            .setOnClick(launchAction(context, MainActivity::class.java))
                            .build()
                    )
                    .setPadding(
                        ModifiersBuilders.Padding.Builder()
                            .setStart(DimensionBuilders.dp(10f))
                            .setEnd(DimensionBuilders.dp(10f))
                            .setTop(DimensionBuilders.dp(8f))
                            .setBottom(DimensionBuilders.dp(8f))
                            .build()
                    )
                    .build()
            )
            .addContent(column)
            .build()
    }

    private fun countColumn(
        label: String,
        value: String,
    ): LayoutElementBuilders.LayoutElement {
        return LayoutElementBuilders.Column.Builder()
            .setWidth(DimensionBuilders.weight(1f))
            .setHorizontalAlignment(HORIZONTAL_ALIGN_CENTER)
            .addContent(text(label, 12f, COLOR_TEXT_SECONDARY))
            .addContent(text(value, 26f, COLOR_TEXT, bold = true))
            .build()
    }

    private fun text(
        value: String,
        sizeSp: Float,
        color: Int,
        bold: Boolean = false,
    ): LayoutElementBuilders.Text {
        val style = LayoutElementBuilders.FontStyle.Builder()
            .setSize(DimensionBuilders.sp(sizeSp))
            .setColor(ColorBuilders.argb(color))
        if (bold) {
            style.setWeight(LayoutElementBuilders.FONT_WEIGHT_BOLD)
        }
        return LayoutElementBuilders.Text.Builder()
            .setText(value)
            .setFontStyle(style.build())
            .setMultilineAlignment(TEXT_ALIGN_CENTER)
            .build()
    }

    private fun footerText(
        context: Context,
        cached: CachedCounts?,
    ): LayoutElementBuilders.Text {
        val footer = if (cached == null) {
            context.getString(R.string.tile_footer_never)
        } else {
            val time = DateFormat.getTimeFormat(context).format(Date(cached.updatedAt))
            context.getString(R.string.tile_footer_updated, time)
        }
        return text(footer, 10f, COLOR_TEXT_SECONDARY)
    }

    /**
     * 底部实时时钟:静态的"当前时间" + 每秒自动跳动的 HH:mm:ss。
     *
     * 动态表达式由系统每秒求值,不会唤醒 app,也不需要让 Tile 每秒重绘
     * (freshness 仍为 60 秒,只用来刷新计数和"更新于"时间)。
     *
     * 注意:照抄已验证可用的写法(BatteryTileService):
     *  - 动态表达式里只放 HH:mm:ss,不要把"当前时间"这种常量前缀拼进去,
     *    表达式链太长时部分渲染器会只渲染出前缀;
     *  - 必须给 setLayoutConstraintsForDynamicText 提供 "00:00:00" 这种最宽约束。
     */
    private fun clockRow(context: Context): LayoutElementBuilders.LayoutElement {
        return LayoutElementBuilders.Row.Builder()
            .setWidth(DimensionBuilders.wrap())
            .setHeight(DimensionBuilders.wrap())
            .setVerticalAlignment(VERTICAL_ALIGN_CENTER)
            .addContent(
                text(context.getString(R.string.tile_clock_label), 11f, COLOR_TEXT_SECONDARY)
            )
            .addContent(hSpacer(4f))
            .addContent(dynamicClockText(context))
            .build()
    }

    /** 静态值兜底(旧渲染器/表达式求值失败时),支持时由系统每秒刷新。 */
    private fun dynamicClockText(context: Context): LayoutElementBuilders.Text {
        val is24Hour = DateFormat.is24HourFormat(context)
        val locale = Locale.getDefault()
        val staticClock = if (is24Hour) {
            SimpleDateFormat("HH:mm:ss", locale).format(Date())
        } else {
            SimpleDateFormat("hh:mm:ss a", locale).format(Date())
        }

        val dynamicClock = try {
            val zone = ZoneId.systemDefault()
            val now = DynamicBuilders.DynamicInstant.platformTimeWithSecondsPrecision()
            val twoDigits = DynamicBuilders.DynamicInt32.IntFormatter.Builder()
                .setMinIntegerDigits(2)
                .build()
            val colon = DynamicBuilders.DynamicString.constant(":")

            if (is24Hour) {
                now.getHour(zone).format(twoDigits)
                    .concat(colon)
                    .concat(now.getMinute(zone).format(twoDigits))
                    .concat(colon)
                    .concat(now.getSecond(zone).format(twoDigits))
            } else {
                // 12 小时制:(hour + 11) % 12 + 1 把 0~23 映射成 1~12
                val hour = now.getHour(zone)
                val hour12 = hour.plus(11).rem(12).plus(1)
                val amPm = DateFormatSymbols.getInstance(locale).amPmStrings
                val suffix = DynamicBuilders.DynamicString
                    .onCondition(hour.lt(12))
                    .use(amPm[0])
                    .elseUse(amPm[1])
                hour12.format(twoDigits)
                    .concat(colon)
                    .concat(now.getMinute(zone).format(twoDigits))
                    .concat(colon)
                    .concat(now.getSecond(zone).format(twoDigits))
                    .concat(DynamicBuilders.DynamicString.constant(" "))
                    .concat(suffix)
            }
        } catch (t: Throwable) {
            // 表达式构建失败也不能拖垮整块 Tile:退回静态时间
            Log.e(TAG, "构建动态时钟失败,退回静态时间", t)
            null
        }

        if (dynamicClock == null) {
            return text(staticClock, 11f, COLOR_TEXT_SECONDARY)
        }

        val layoutPattern = if (is24Hour) "00:00:00" else "00:00:00 AM"
        return LayoutElementBuilders.Text.Builder()
            .setText(
                TypeBuilders.StringProp.Builder(staticClock)
                    .setDynamicValue(dynamicClock)
                    .build()
            )
            // 预留最宽情况"00:00:00"的宽度,避免数字每秒变化时布局抖动
            .setLayoutConstraintsForDynamicText(
                TypeBuilders.StringLayoutConstraint.Builder(layoutPattern).build()
            )
            .setFontStyle(
                LayoutElementBuilders.FontStyle.Builder()
                    .setSize(DimensionBuilders.sp(11f))
                    .setColor(ColorBuilders.argb(COLOR_TEXT_SECONDARY))
                    .build()
            )
            .build()
    }

    private fun spacer(heightDp: Float): LayoutElementBuilders.Spacer =
        LayoutElementBuilders.Spacer.Builder()
            .setHeight(DimensionBuilders.dp(heightDp))
            .build()

    private fun hSpacer(widthDp: Float): LayoutElementBuilders.Spacer =
        LayoutElementBuilders.Spacer.Builder()
            .setWidth(DimensionBuilders.dp(widthDp))
            .setHeight(DimensionBuilders.dp(1f))
            .build()

    private fun launchAction(context: Context, activityClass: Class<*>): ActionBuilders.Action {
        val androidActivity = ActionBuilders.AndroidActivity.Builder()
            .setPackageName(context.packageName)
            .setClassName(activityClass.name)
            .build()
        return ActionBuilders.LaunchAction.Builder()
            .setAndroidActivity(androidActivity)
            .build()
    }
}
