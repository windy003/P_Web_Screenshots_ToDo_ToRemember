package com.toremember.watch

import android.content.Context

/** 最近一次成功从服务器拿到的五个数量。 */
data class CachedCounts(
    val big: Int,
    val small: Int,
    val todo: Int,
    val spL: Int,
    val spS: Int,
    val updatedAt: Long,
)

/**
 * 手表端只需要记住一个服务器地址和最近一次成功的结果。
 * 小部件(Tile)和应用界面共用这份缓存:网络不可用时继续显示上一次的数据。
 */
object WatchPrefs {
    private const val PREFS_NAME = "watch_prefs"

    /** 和手机端小部件预填的默认地址保持一致。 */
    const val DEFAULT_BASE_URL = "http://192.168.2.56:5011"

    private const val KEY_BASE_URL = "base_url"
    private const val KEY_COUNT_BIG = "count_big"
    private const val KEY_COUNT_SMALL = "count_small"
    private const val KEY_COUNT_TODO = "count_todo"
    private const val KEY_COUNT_SP_L = "count_sp_l"
    private const val KEY_COUNT_SP_S = "count_sp_s"
    private const val KEY_UPDATED_AT = "updated_at"
    private const val KEY_LAST_REFRESH_AT = "last_refresh_at"

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    /** 允许用户只填 "192.168.2.56:5011",自动补上 http:// 和去掉结尾的 /。 */
    fun normalizeBaseUrl(raw: String): String {
        var value = raw.trim()
        if (value.isEmpty()) return DEFAULT_BASE_URL
        if (!value.startsWith("http://", ignoreCase = true) &&
            !value.startsWith("https://", ignoreCase = true)
        ) {
            value = "http://$value"
        }
        return value.trimEnd('/')
    }

    fun getBaseUrl(context: Context): String =
        normalizeBaseUrl(prefs(context).getString(KEY_BASE_URL, DEFAULT_BASE_URL) ?: DEFAULT_BASE_URL)

    fun saveBaseUrl(context: Context, raw: String) {
        prefs(context).edit().putString(KEY_BASE_URL, normalizeBaseUrl(raw)).apply()
    }

    /** 返回 null 表示这台手表还没有成功刷新过。 */
    fun getCached(context: Context): CachedCounts? {
        val prefs = prefs(context)
        val updatedAt = prefs.getLong(KEY_UPDATED_AT, 0L)
        if (updatedAt <= 0L) return null
        return CachedCounts(
            big = prefs.getInt(KEY_COUNT_BIG, 0),
            small = prefs.getInt(KEY_COUNT_SMALL, 0),
            todo = prefs.getInt(KEY_COUNT_TODO, 0),
            spL = prefs.getInt(KEY_COUNT_SP_L, 0),
            spS = prefs.getInt(KEY_COUNT_SP_S, 0),
            updatedAt = updatedAt,
        )
    }

    /**
     * 用户最后一次"手动刷新"(小部件刷新按钮或主界面刷新)的时间,用于小部件上
     * "距上次刷新"的计时。Tile 的后台自动刷新**不会**更新它。
     * 返回 0 表示还没有手动刷新过。
     */
    fun getLastRefreshAt(context: Context): Long =
        prefs(context).getLong(KEY_LAST_REFRESH_AT, 0L)

    fun markRefreshed(
        context: Context,
        timeMillis: Long = System.currentTimeMillis(),
    ) {
        prefs(context).edit().putLong(KEY_LAST_REFRESH_AT, timeMillis).apply()
    }

    fun saveCounts(
        context: Context,
        big: Int,
        small: Int,
        todo: Int,
        spL: Int,
        spS: Int,
        timeMillis: Long = System.currentTimeMillis(),
    ): CachedCounts {
        val cached = CachedCounts(big, small, todo, spL, spS, timeMillis)
        prefs(context).edit()
            .putInt(KEY_COUNT_BIG, big)
            .putInt(KEY_COUNT_SMALL, small)
            .putInt(KEY_COUNT_TODO, todo)
            .putInt(KEY_COUNT_SP_L, spL)
            .putInt(KEY_COUNT_SP_S, spS)
            .putLong(KEY_UPDATED_AT, timeMillis)
            .apply()
        return cached
    }
}
