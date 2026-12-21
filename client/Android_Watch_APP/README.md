# 三星手表(Wear OS)客户端

给三星 Galaxy Watch(Wear OS 3 及以上)用的计数客户端,读取服务端的
`/api/folders` 接口,显示 **大 / 小 / 待** 和 **精大 / 精小** 五个文件夹的图片数量
(左列为大/小/待,右列为精大/精小)。

## 功能

- **手表小组件(Tile)**:在表盘上向左滑即可看到,左列显示大/小/待,右列显示精大/精小;
  下方有「刷新」按钮,点一下会立即重新请求服务器并更新数字。
  点数字区域则打开完整应用。
- **应用界面**:同样的五个数字 + 「刷新」按钮,并显示"更新于 HH:mm"。
- **服务器地址设置**:应用内「服务器设置」可修改地址,默认
  `http://192.168.2.56:5011`,和手机端小部件保持一致。
- 网络失败时继续显示上一次成功获取的数据,并标注「离线 · 更新于 …」。

## 构建

用 Android Studio 打开 `Client/Android_Watch_APP` 目录即可。

工程已经固定使用 Gradle 8.7(`gradle/wrapper/gradle-wrapper.properties`)。
如果此前 Android Studio 提示下载 `gradle-9.0.0-bin.zip` 超时,是因为第一次打开时
工程里还没有 wrapper 配置;现在重新 **Sync Project with Gradle Files** 即可,
本机 `~/.gradle/wrapper/dists` 里已经有 8.7,不会再联网下载。

命令行构建(可选):

```powershell
cd Client/Android_Watch_APP
gradle assembleDebug
# 或者安装好 wrapper 后: .\gradlew.bat assembleDebug
```

APK 输出在 `app/build/outputs/apk/debug/app-debug.apk`。

## 安装到手表

1. 手表和电脑连同一个 Wi-Fi;手表「设置 → 关于手表 → 软件信息」连点版本号
   打开开发者模式,再在「开发者选项」里打开「无线调试」,记下 IP 和端口。
2. ```powershell
   adb connect 192.168.x.x:5555
   adb install -r app\build\outputs\apk\debug\app-debug.apk
   ```
   也可以直接在 Android Studio 里把手表选为运行目标。
3. 在手表上打开「截图待办」,进入「服务器设置」填上电脑地址(例如
   `http://192.168.2.56:5011`),保存。

## 添加手表小组件(Tile)

1. 在表盘界面**向左滑**,滑到小组件列表底部,点「编辑」/「添加小组件」。
2. 找到「大/小/待/精 计数」,添加即可。
3. 部分三星手表也可以在手机上的 **Galaxy Wearable** App →
   「手表设置 → 应用 → 小组件」里勾选。

## 服务器要求

服务端 `server/Web_Server/app.py` 默认监听 `0.0.0.0:5000`,本机实际跑在
`5011` 端口(见 `.env`)。手表只需要能访问 `http://<电脑IP>:<端口>/api/folders`。
