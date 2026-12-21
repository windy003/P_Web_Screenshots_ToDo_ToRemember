# 30 天到期检查脚本

后台常驻服务,每天 8:00(`CHECK_START_HOUR`)检查两个 30d 文件夹
(`30d_L` / `30d_S`,路径在 `server/Web_Server/.env` 里配置)下的 `records.json`,
把加入满 30 天(`DAYS_THRESHOLD`)的图片挪回对应的精文件夹,并清掉记录:

- `30d_L` 里的图片 -> `Special_Picked_L/releasing/`
- `30d_S` 里的图片 -> `Special_Picked_S/releasing/`

`records.json` 的格式是"文件名 -> 加入日期":

```json
{
  "2026-12-15 10 20 30.jpg": "2026-12-15",
  "Screenshot_20261216_193241_MyBrowser.jpg": "2026-12-16"
}
```

网页/App 浏览两个精文件夹时,全屏查看页的"30d"按钮会把图片挪进对应的 30d
文件夹,并往 `records.json` 里写入当天日期。30 天后本脚本把它挪回精文件夹的
`releasing`(网页/App 立刻能看到),mtime 重置为挪回的时刻(在精文件夹里算最新的,
不会被"超过 50 张删最旧"立刻删掉)。

## 运行

脚本只用 Python 标准库,没有额外依赖。目录里带了一个空的 `.venv`,直接双击
`Run_30_Days_Check.cmd` 就会在后台启动;也可以手动:

```bat
.venv\Scripts\python check_30_days.py
```

或者用 PowerShell:

```powershell
.\check_start.ps1     # 后台启动
.\check_close.ps1     # 停止
.\check_restart.ps1   # 重启
```

## 手动测试

```bat
.venv\Scripts\python check_30_days.py --once --dry-run   # 只打印会处理哪些图片,不移动
.venv\Scripts\python check_30_days.py --once             # 立刻检查一次(不等 8:00)
```

`.env` 里可加下面这些配置覆盖默认值:

```
DAYS_THRESHOLD=30
CHECK_START_HOUR=8
CHECK_INTERVAL_SECONDS=60
```
