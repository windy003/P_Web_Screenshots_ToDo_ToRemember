package com.toremember.watch

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.net.HttpURLConnection
import java.net.URL

/** 服务端 /api/folders 返回的五个计数。 */
data class Counts(
    val big: Int,
    val small: Int,
    val todo: Int,
    val spL: Int,
    val spS: Int,
)

object WatchApi {
    private const val KEY_BIG = "Large_To_Remember"
    private const val KEY_SMALL = "Small_To_Remember"
    private const val KEY_TODO = "ToDo"
    private const val KEY_SP_L = "Special_Picked_L"
    private const val KEY_SP_S = "Special_Picked_S"

    private fun foldersUrl(baseUrl: String): String =
        "${WatchPrefs.normalizeBaseUrl(baseUrl)}/api/folders"

    /**
     * 同步请求 /api/folders,调用方自己负责放在后台线程执行。
     * 返回 null 表示网络错误、超时或者响应不是预期的格式。
     */
    fun fetchCounts(baseUrl: String, timeoutMs: Int = 5000): Counts? {
        var connection: HttpURLConnection? = null
        return try {
            connection = URL(foldersUrl(baseUrl)).openConnection() as HttpURLConnection
            connection.connectTimeout = timeoutMs
            connection.readTimeout = timeoutMs
            connection.requestMethod = "GET"
            connection.setRequestProperty("Accept", "application/json")
            if (connection.responseCode != HttpURLConnection.HTTP_OK) {
                null
            } else {
                val text = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                parseCounts(text)
            }
        } catch (e: Exception) {
            null
        } finally {
            connection?.disconnect()
        }
    }

    suspend fun fetchCountsAsync(baseUrl: String, timeoutMs: Int = 5000): Counts? =
        withContext(Dispatchers.IO) { fetchCounts(baseUrl, timeoutMs) }

    private fun parseCounts(text: String): Counts? {
        return try {
            val array = JSONArray(text)
            var big = 0
            var small = 0
            var todo = 0
            var spL = 0
            var spS = 0
            var matched = 0
            for (i in 0 until array.length()) {
                val item = array.optJSONObject(i) ?: continue
                val count = item.optInt("count", 0)
                when (item.optString("key")) {
                    KEY_BIG -> {
                        big = count
                        matched++
                    }
                    KEY_SMALL -> {
                        small = count
                        matched++
                    }
                    KEY_TODO -> {
                        todo = count
                        matched++
                    }
                    KEY_SP_L -> {
                        spL = count
                        matched++
                    }
                    KEY_SP_S -> {
                        spS = count
                        matched++
                    }
                }
            }
            // 一个已知的 key 都没匹配上,说明拿到的不是这个服务的响应
            if (matched == 0) null else Counts(big, small, todo, spL, spS)
        } catch (e: Exception) {
            null
        }
    }
}
