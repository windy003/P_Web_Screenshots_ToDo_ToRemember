"""
后台常驻服务(需要一直运行,Ctrl+C 停止)。

每天 CHECK_START_HOUR 点(默认 8:00)检查两个 30d 文件夹(30d_L / 30d_S)里的
records.json,把加入满 DAYS_THRESHOLD 天(默认 30 天)的图片挪回对应的精文件夹
(30d_L -> Special_Picked_L/releasing,30d_S -> Special_Picked_S/releasing),
并从 records.json 里清掉这条记录。

records.json 的格式(文件名 -> 加入日期 "YYYY-MM-DD"):
    {
      "2026-12-15 10 20 30.jpg": "2026-12-15",
      "Screenshot_20261216_193241_MyBrowser.jpg": "2026-12-16"
    }
Web_Server 里的"30d"按钮把图片挪进 30d 文件夹时会往这个文件里加记录。

图片挪回精文件夹时会把 mtime 重置为当前时间,这样它在精文件夹里算"最新的",
不会被 Move_To_3_Days_Later_Script 每天 8:00 的"精文件夹最多保留 50 张,
从最旧的删"给立刻删掉。

路径和配置都从 server/Web_Server/.env 读取(30d_L / 30d_S / Special_Picked_L /
Special_Picked_S),也可以在 .env 里加下面这些同名配置覆盖默认值:
    DAYS_THRESHOLD=30
    CHECK_START_HOUR=8
    CHECK_INTERVAL_SECONDS=60

用法:
    python check_30_days.py              # 常驻运行,每天 8:00 检查一次
    python check_30_days.py --once       # 立刻检查一次然后退出(不管现在几点)
    python check_30_days.py --once --dry-run   # 只打印会处理哪些图片,不实际移动
    python check_30_days.py --once --env 路径  # 指定别的 .env 来测试
"""
import argparse
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = SCRIPT_DIR.parent / "Web_Server" / ".env"

# (30d 文件夹的 key, 对应的精文件夹 key)
THIRTY_DAYS_PAIRS = [
    ("30d_L", "Special_Picked_L"),
    ("30d_S", "Special_Picked_S"),
]

RECORDS_FILENAME = "records.json"
RELEASING_DIR_NAME = "releasing"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}

DEFAULT_DAYS_THRESHOLD = 30
DEFAULT_START_HOUR = 8
DEFAULT_CHECK_INTERVAL_SECONDS = 60


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def load_env(path: Path) -> dict:
    """读取 .env 里的 KEY=VALUE(只做简单解析,不依赖第三方库)。"""
    values = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def load_records(records_path: Path) -> dict:
    if not records_path.is_file():
        return {}
    try:
        data = json.loads(records_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        log(f"读取 {records_path} 失败,跳过: {exc}")
        return {}
    return data if isinstance(data, dict) else {}


def save_records(records_path: Path, records: dict) -> None:
    """先写临时文件再替换,避免 Web_Server 同一时刻读到写了一半的文件。"""
    tmp_path = records_path.with_name(records_path.name + ".tmp")
    tmp_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, records_path)


def unique_dest(dest_dir: Path, filename: str) -> Path:
    dest = dest_dir / filename
    if not dest.exists():
        return dest
    stem, suffix = Path(filename).stem, Path(filename).suffix
    return dest_dir / f"{stem}_{int(time.time())}{suffix}"


def process_pair(
    thirty_key: str,
    special_key: str,
    thirty_path: Path,
    special_path: Path,
    today: datetime,
    days_threshold: int,
    dry_run: bool = False,
) -> None:
    records_path = thirty_path / RECORDS_FILENAME
    records = load_records(records_path)
    if not records:
        return

    dest_dir = special_path / RELEASING_DIR_NAME
    remaining = {}
    changed = False

    for filename, added in records.items():
        try:
            added_date = datetime.strptime(str(added)[:10], "%Y-%m-%d")
        except ValueError:
            log(f"[{thirty_key}] 记录日期格式不对,保留原样: {filename} -> {added!r}")
            remaining[filename] = added
            continue

        age_days = (today.date() - added_date.date()).days
        if age_days < days_threshold:
            remaining[filename] = added
            continue

        src = thirty_path / filename
        if not src.is_file():
            log(f"[{thirty_key}] 已满 {age_days} 天但文件不存在,清掉记录: {filename}")
            changed = True
            continue

        if dry_run:
            log(f"[{thirty_key}] (dry-run) 已满 {age_days} 天,将移动: {filename} -> {special_key}/{RELEASING_DIR_NAME}/")
            remaining[filename] = added
            continue

        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = unique_dest(dest_dir, filename)
        shutil.move(str(src), str(dest))
        # 挪回精文件夹后算新加入的,重置 mtime,避免被"超过 50 张删最旧"立刻删掉。
        now = time.time()
        os.utime(dest, (now, now))
        log(f"[{thirty_key}] 已满 {age_days} 天,移动: {filename} -> {special_key}/{RELEASING_DIR_NAME}/{dest.name}")
        changed = True

    if changed and not dry_run:
        save_records(records_path, remaining)
        log(f"[{thirty_key}] 已清理 {len(records) - len(remaining)} 条记录,剩余 {len(remaining)} 条。")


def run_check(env: dict, today: datetime, dry_run: bool = False) -> None:
    days_threshold = int(env.get("DAYS_THRESHOLD", str(DEFAULT_DAYS_THRESHOLD)))
    for thirty_key, special_key in THIRTY_DAYS_PAIRS:
        raw_thirty = env.get(thirty_key)
        raw_special = env.get(special_key)
        if not raw_thirty or not raw_special:
            log(f"[{thirty_key}] 未在 .env 中配置 {thirty_key} 或 {special_key},跳过")
            continue
        process_pair(
            thirty_key,
            special_key,
            Path(raw_thirty).expanduser(),
            Path(raw_special).expanduser(),
            today,
            days_threshold,
            dry_run=dry_run,
        )


def parse_args():
    parser = argparse.ArgumentParser(description="每天 8:00 检查 30d 文件夹里到期的图片并挪回精文件夹")
    parser.add_argument("--once", action="store_true", help="立刻检查一次后退出,不等 8:00")
    parser.add_argument("--dry-run", action="store_true", help="只打印不移动(配合 --once 测试用)")
    parser.add_argument("--env", default=str(DEFAULT_ENV_PATH), help=".env 文件路径")
    return parser.parse_args()


def main():
    args = parse_args()
    env_path = Path(args.env)

    if args.once:
        run_check(load_env(env_path), datetime.now(), dry_run=args.dry_run)
        return

    log(f"服务启动,每天 {DEFAULT_START_HOUR}:00 检查两个 30d 文件夹,到期图片挪回精文件夹。.env: {env_path}")
    last_checked_date = None
    try:
        while True:
            env = load_env(env_path)
            start_hour = float(env.get("CHECK_START_HOUR", str(DEFAULT_START_HOUR)))
            interval_seconds = float(env.get("CHECK_INTERVAL_SECONDS", str(DEFAULT_CHECK_INTERVAL_SECONDS)))
            days_threshold = int(env.get("DAYS_THRESHOLD", str(DEFAULT_DAYS_THRESHOLD)))

            now = datetime.now()
            hour_int = int(start_hour)
            minute_int = int(round((start_hour - hour_int) * 60))
            run_time = now.replace(hour=hour_int, minute=minute_int, second=0, microsecond=0)

            if now >= run_time and last_checked_date != now.date():
                log(f"开始每日检查(满 {days_threshold} 天的图片挪回精文件夹)…")
                run_check(env, now)
                last_checked_date = now.date()
                log("每日检查完成。")

            time.sleep(interval_seconds)
    except KeyboardInterrupt:
        log("收到停止信号,服务退出。")


if __name__ == "__main__":
    main()
