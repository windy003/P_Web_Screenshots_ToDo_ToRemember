package com.toremember.watch

import android.content.Context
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
import java.time.Instant
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 手表上的"小组件"(Wear OS Tile):左列显示大/小/待,右列显示精大/精小,下方一个"刷新"按钮。
 *
 * 重要:onTileRequest 必须尽快返回,否则系统会等不及、显示一片空白/全黑。
 * 所以这里**不在绘制时等待网络**:直接用本地缓存画出来,再后台异步拉数据,
 * 拉到新数据后调用 requestUpdate 让系统重画一次。
 *
 * - "刷新"按钮使用 LoadAction:点击后不跳转任何界面,系统会带着
 *   lastClickableId 重新调用 onTileRequest。我们借此把"距刷新"计时归零,
 *   并在后台立即拉一次新数据。
 * - 点数量区域打开完整的应用界面。
 */
class TodoTileService : TileService() {

    companion object {
        private const val TAG = "TodoTileService"
        private const val FRESHNESS_INTERVAL_MS = 60_000L
        private const val STALE_AFTER_MS = 60_000L
        private const val FETCH_TIMEOUT_MS = 3000
        private const val RESOURCES_VERSION = "1"

        /** 刷新按钮的 Clickable id,用来判断 onTileRequest 是不是由点击刷新触发。 */
        private const val CLICK_REFRESH = "refresh"

        private const val COLOR_TEXT = 0xFFFFFFFF.toInt()
        private const val COLOR_TEXT_SECONDARY = 0xB3FFFFFF.toInt()
        private const val COLOR_ACCENT = 0xFF3D7EBF.toInt()
        // 与手机/PC 小部件一致:名称蓝色,数值红色
        private const val COLOR_ROW_LABEL = 0xFF1A73E8.toInt()
        private const val COLOR_ROW_VALUE = 0xFFE53935.toInt()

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
                            appContext, fresh.big, fresh.small, fresh.todo,
                            fresh.spL, fresh.spS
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

        // "刷新"按钮是 LoadAction:点击后系统不会打开新界面,而是带着被点击的
        // clickable id 再次调用这里。此时立刻把"距刷新"计时归零,并后台拉新数据。
        if (requestParams.currentState.lastClickableId == CLICK_REFRESH) {
            WatchPrefs.markRefreshed(appContext)
            refreshInBackground(appContext)
        }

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

        // 左列:大/小/待;右列:精大/精小
        val leftColumn = LayoutElementBuilders.Column.Builder()
            .setWidth(DimensionBuilders.weight(1f))
            .setHorizontalAlignment(HORIZONTAL_ALIGN_CENTER)
            .addContent(countRow(context.getString(R.string.label_big), cached?.big?.toString() ?: unknown))
            .addContent(countRow(context.getString(R.string.label_small), cached?.small?.toString() ?: unknown))
            .addContent(countRow(context.getString(R.string.label_todo), cached?.todo?.toString() ?: unknown))
            .build()

        // 右列两行左对齐(外层居中、内层靠左),让"精大:"和"精小:"开头的"精"字上下对齐
        val rightRows = LayoutElementBuilders.Column.Builder()
            .setWidth(DimensionBuilders.wrap())
            .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_START)
            .addContent(countRow(context.getString(R.string.label_sp_l), cached?.spL?.toString() ?: unknown))
            .addContent(countRow(context.getString(R.string.label_sp_s), cached?.spS?.toString() ?: unknown))
            .build()
        val rightColumn = LayoutElementBuilders.Column.Builder()
            .setWidth(DimensionBuilders.weight(1f))
            .setHorizontalAlignment(HORIZONTAL_ALIGN_CENTER)
            .addContent(rightRows)
            .build()

        val countsRow = LayoutElementBuilders.Row.Builder()
            .setWidth(DimensionBuilders.expand())
            .setVerticalAlignment(VERTICAL_ALIGN_CENTER)
            .addContent(leftColumn)
            .addContent(rightColumn)
            .build()

        val refreshButton = LayoutElementBuilders.Box.Builder()
            .setModifiers(
                ModifiersBuilders.Modifiers.Builder()
                    .setClickable(
                        ModifiersBuilders.Clickable.Builder()
                            .setId(CLICK_REFRESH)
                            .setOnClick(loadAction())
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
            .addContent(text(context.getString(R.string.tile_title), 14f, COLOR_TEXT, bold = true))
            .addContent(spacer(4f))
            .addContent(countsRow)
            .addContent(spacer(4f))
            .addContent(refreshButton)
            .addContent(spacer(4f))
            .addContent(elapsedRow(context, cached))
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

    private fun countRow(
        label: String,
        value: String,
    ): LayoutElementBuilders.LayoutElement {
        return LayoutElementBuilders.Row.Builder()
            .setWidth(DimensionBuilders.wrap())
            .setHeight(DimensionBuilders.wrap())
            .setVerticalAlignment(VERTICAL_ALIGN_CENTER)
            .addContent(text("$label:", 12f, COLOR_ROW_LABEL, bold = true))
            .addContent(hSpacer(2f))
            .addContent(text(value, 18f, COLOR_ROW_VALUE, bold = true))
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

    /**
     * 底部"距上次刷新"计时:从用户最后一次手动刷新开始每秒增加,手动刷新后归零。
     *
     * 计时起点取 [WatchPrefs.getLastRefreshAt](小部件刷新按钮 / 主界面刷新时写入),
     * Tile 自身的后台自动刷新不会重置它,所以这里显示的是"距离上次手动刷新多久"。
     * 旧版本没有这个时间时,退回用缓存里的 updatedAt,避免一上来显示 0。
     *
     * 动态表达式由系统每秒求值,不会唤醒 app,也不需要让 Tile 每秒重绘
     * (freshness 仍为 60 秒,只用来刷新计数)。
     *
     * 注意:照抄已验证可用的写法(BatteryTileService):
     *  - 动态表达式里只放 HH:mm:ss,不要把"已过"这种常量前缀拼进去,
     *    表达式链太长时部分渲染器会只渲染出前缀;
     *  - 必须给 setLayoutConstraintsForDynamicText 提供 "00:00:00" 这种最宽约束。
     */
    private fun elapsedRow(
        context: Context,
        cached: CachedCounts?,
    ): LayoutElementBuilders.LayoutElement {
        val startAt = WatchPrefs.getLastRefreshAt(context)
            .takeIf { it > 0L }
            ?: cached?.updatedAt
        return LayoutElementBuilders.Row.Builder()
            .setWidth(DimensionBuilders.wrap())
            .setHeight(DimensionBuilders.wrap())
            .setVerticalAlignment(VERTICAL_ALIGN_CENTER)
            .addContent(
                text(context.getString(R.string.tile_elapsed_label), 11f, COLOR_TEXT_SECONDARY)
            )
            .addContent(hSpacer(4f))
            .addContent(dynamicElapsedText(startAt))
            .build()
    }

    /** 静态值兜底(旧渲染器/表达式求值失败时),支持时由系统每秒刷新。 */
    private fun dynamicElapsedText(startAtMillis: Long?): LayoutElementBuilders.Text {
        val elapsedSeconds = if (startAtMillis != null) {
            ((System.currentTimeMillis() - startAtMillis) / 1000L).coerceAtLeast(0L)
        } else {
            0L
        }
        val staticElapsed = formatElapsed(elapsedSeconds)

        val dynamicElapsed = if (startAtMillis == null) {
            null
        } else {
            try {
                val start = DynamicBuilders.DynamicInstant
                    .withSecondsPrecision(Instant.ofEpochSecond(startAtMillis / 1000L))
                val now = DynamicBuilders.DynamicInstant.platformTimeWithSecondsPrecision()
                val elapsed = start.durationUntil(now)
                val twoDigits = DynamicBuilders.DynamicInt32.IntFormatter.Builder()
                    .setMinIntegerDigits(2)
                    .build()
                val colon = DynamicBuilders.DynamicString.constant(":")
                elapsed.getHoursPart().format(twoDigits)
                    .concat(colon)
                    .concat(elapsed.getMinutesPart().format(twoDigits))
                    .concat(colon)
                    .concat(elapsed.getSecondsPart().format(twoDigits))
            } catch (t: Throwable) {
                // 表达式构建失败也不能拖垮整块 Tile:退回静态计时
                Log.e(TAG, "构建计时表达式失败,退回静态计时", t)
                null
            }
        }

        if (dynamicElapsed == null) {
            return text(staticElapsed, 13f, COLOR_TEXT, bold = true)
        }

        return LayoutElementBuilders.Text.Builder()
            .setText(
                TypeBuilders.StringProp.Builder(staticElapsed)
                    .setDynamicValue(dynamicElapsed)
                    .build()
            )
            // 预留"00:00:00"的宽度,避免数字每秒变化时布局抖动
            .setLayoutConstraintsForDynamicText(
                TypeBuilders.StringLayoutConstraint.Builder("00:00:00").build()
            )
            .setFontStyle(
                LayoutElementBuilders.FontStyle.Builder()
                    .setSize(DimensionBuilders.sp(13f))
                    .setColor(ColorBuilders.argb(COLOR_TEXT))
                    .setWeight(LayoutElementBuilders.FONT_WEIGHT_BOLD)
                    .build()
            )
            .build()
    }

    /** 把秒数格式化成 HH:mm:ss。 */
    private fun formatElapsed(totalSeconds: Long): String {
        val hours = totalSeconds / 3600L
        val minutes = (totalSeconds % 3600L) / 60L
        val seconds = totalSeconds % 60L
        return String.format(Locale.US, "%02d:%02d:%02d", hours, minutes, seconds)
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

    /** 就地在当前小部件上刷新:让系统重新调用 onTileRequest,不跳转界面。 */
    private fun loadAction(): ActionBuilders.Action =
        ActionBuilders.LoadAction.Builder().build()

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
