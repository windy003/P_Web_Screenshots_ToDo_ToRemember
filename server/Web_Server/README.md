# 服务端(Flask)

在 Win11 上运行,把五个本地文件夹通过网页和 API 暴露出去。

## 配置

复制 `.env.example` 为 `.env`,把五个 key 的值改成你自己的文件夹路径(某一项留空/删除表示不启用该分类):

```
Small_To_Remember=D:\Pictures\Small_To_Remember
Large_To_Remember=D:\Pictures\Large_To_Remember
ToDo=D:\Pictures\ToDo
Special_Picked_L=D:\Pictures\Special_Picked_L
Special_Picked_S=D:\Pictures\Special_Picked_S
```

## 运行

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

默认监听 `0.0.0.0:5000`(局域网内其它设备,比如手机,也能通过电脑的局域网 IP 访问)。

## 到期文件夹(Reached_3_Days)

网页/API 显示和浏览的都是每个文件夹下 `Reached_3_Days` 子文件夹里的图片,
而不是文件夹本身的图片。把图片从原始文件夹挪到 `Reached_3_Days` 是
`server/Move_To_3_Days_Later_Script` 里的脚本负责的(图片放满 3 天才会被挪过去),
详见那个文件夹的 README。

## 接口

- `GET /` 网页首页,显示五个文件夹卡片和各自(`releasing` 里)的图片数量。
- `GET /api/folders` 返回五个文件夹的 `{key, count, browse_url, configured}` 列表。
- `GET /api/folders/<key>/count` 返回单个文件夹的图片数量,`key` 是 `Small_To_Remember` / `Large_To_Remember` / `ToDo` / `Special_Picked_L` / `Special_Picked_S` 之一。
- `GET /browse/<key>` 图片网格浏览页,按图片修改时间从旧到新排序。
- `GET /view/<key>/<index>` 单张图片全屏查看页,支持"上一张/下一张"、"移到精"和"删除"
  (点击图片可以显示/隐藏悬浮的操作按钮,也支持键盘左右方向键、空格/Esc)。
- `GET /media/<key>/<filename>` 图片原始文件。
- `POST /api/pick/<key>/<filename>` "移到精"按钮调用的接口:大(`Large_To_Remember`)
  的图片挪进 `Special_Picked_L`,小(`Small_To_Remember`)的挪进 `Special_Picked_S`,
  保留原修改时间,支持撤销。`ToDo` 和两个精文件夹本身不支持这个操作。
  两个精文件夹每天 8:00 由 `Move_To_3_Days_Later_Script` 清理,各自最多保留 50 张
  (从最旧的删)。
- `POST /api/postpone/<key>/<filename>` "3天后"按钮(安卓端全屏页提供,大/小文件夹)调用的接口:
  把图片从 `releasing` 挪回父文件夹(该分类的文件夹根目录)并重置修改时间,重新开始 3 天计时;
  3 天后由 `Move_To_3_Days_Later_Script` 按原有流程挪进 `Reached_3_Days` 再匀速放出。支持撤销。
  `ToDo` 和两个精文件夹不走 3 天流程,不支持该操作。
- `POST /api/delete/<key>/<filename>` "删除"按钮调用的接口:把图片挪进 `.trash` 暂存,
  支持撤销;`.trash` 每天 8:00 检查,超过 50 张时从最早删除的开始清掉,只留 50 张。

PC 托盘客户端和 Android 小部件都是通过 `/api/folders/<key>/count` 拿到数量和浏览地址的。

## 安卓手机端

服务端通过请求头 User-Agent 里的 `Android` 识别安卓手机端(包括客户端 WebView 和手机浏览器):
全屏查看页不显示"移到精"和"30d"按钮,对应的 `/api/pick/...`、`/api/30d/...` 接口也会返回 403。
电脑浏览器访问不受影响,按钮照常显示。
