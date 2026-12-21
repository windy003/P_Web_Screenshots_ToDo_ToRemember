package com.toremember.widget

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * 通过 adb install -r / Android Studio 覆盖安装后,系统会发送 MY_PACKAGE_REPLACED。
 * 此时桌面上的小部件实例和 WidgetPrefs 里保存的配置都还在,只是旧进程被杀掉了;
 * 这里主动拉起刷新服务并刷新所有已有小部件,避免必须删掉小部件重新添加。
 *
 * 即使安装后没有手动打开 App(例如只执行了 installDebug),也能靠这个广播恢复刷新。
 */
class PackageReplacedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        // 先拉起前台服务,保证网络请求还没完成时进程不会被系统回收;
        // 某些系统版本可能限制后台启动前台服务,失败了也继续直接刷新一次。
        runCatching { ImageCountWidgetProvider.startRefreshService(context) }
        ImageCountWidgetProvider.updateAllWidgets(context)
    }
}
