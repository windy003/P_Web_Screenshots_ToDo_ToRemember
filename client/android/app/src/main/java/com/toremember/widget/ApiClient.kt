package com.toremember.widget

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class FolderApiResult(
    val count: String,
    val browseUrl: String?,
)

object ApiClient {
    /** 同步请求,调用方需要自己在后台线程执行。返回 null 表示请求失败。 */
    fun fetchFolderInfo(apiUrl: String): FolderApiResult? {
        return try {
            val connection = URL(apiUrl).openConnection() as HttpURLConnection
            connection.connectTimeout = 5000
            connection.readTimeout = 5000
            connection.requestMethod = "GET"
            connection.inputStream.use { stream ->
                val text = stream.bufferedReader(Charsets.UTF_8).readText()
                val json = JSONObject(text)
                FolderApiResult(
                    count = if (json.has("count")) json.get("count").toString() else "?",
                    browseUrl = if (json.has("browse_url") && !json.isNull("browse_url")) {
                        json.getString("browse_url")
                    } else null,
                )
            }
        } catch (e: Exception) {
            null
        }
    }

    /**
     * 从任意一个服务端地址(比如 http://192.168.2.56:5011/browse/ToDo 或
     * http://192.168.2.56:5011/api/folders/ToDo/count)里取出协议+主机+端口,
     * 即 http://192.168.2.56:5011。解析失败返回 null。
     */
    fun serverBaseUrl(url: String): String? {
        return try {
            val parsed = URL(url.trim())
            val port = if (parsed.port > 0) ":${parsed.port}" else ""
            "${parsed.protocol}://${parsed.host}$port"
        } catch (e: Exception) {
            null
        }
    }

    /**
     * 请求 {baseUrl}/api/folders,返回 key -> 图片数量(如 "ToDo" -> 3)。
     * 返回 null 表示请求失败、超时或者响应不是预期的格式。
     */
    fun fetchFolderCounts(baseUrl: String): Map<String, Int>? {
        return try {
            val connection = URL("$baseUrl/api/folders").openConnection() as HttpURLConnection
            connection.connectTimeout = 5000
            connection.readTimeout = 5000
            connection.requestMethod = "GET"
            if (connection.responseCode != HttpURLConnection.HTTP_OK) {
                null
            } else {
                connection.inputStream.bufferedReader(Charsets.UTF_8).use { stream ->
                    val array = JSONArray(stream.readText())
                    val counts = HashMap<String, Int>()
                    for (i in 0 until array.length()) {
                        val item = array.optJSONObject(i) ?: continue
                        val key = item.optString("key")
                        if (key.isNotEmpty() && item.has("count")) {
                            counts[key] = item.optInt("count", 0)
                        }
                    }
                    counts.ifEmpty { null }
                }
            }
        } catch (e: Exception) {
            null
        }
    }
}
