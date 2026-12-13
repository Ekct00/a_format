"""借助 Everything 索引找出视频文件，去掉文件名里的广告网址，只留干净番号。

用法（默认只预览，不改名）：
    python clean_mp4.py
    python clean_mp4.py --strip-tags          # 连 LTX / restored / uncensored 等水印标签一起去掉
    python clean_mp4.py --path "E:\\迅雷下载"  # 只处理指定目录
    python clean_mp4.py --apply               # 真正执行重命名

重命名明细会追加写入 rename_log.csv，方便回溯。
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path

from everything_sdk import DEFAULT_DLL, Everything, EverythingError

# ---------------------------------------------------------------- 网址相关规则

# 只关心“像域名”的片段，避免把番号里的连字符误判为网址
TLDS = ("com|net|org|la|me|xyz|cc|tv|info|icu|life|top|vip|club|site|"
        "online|shop|app|cn|tw|jp|kr|hk|ru|io|sx|pw|biz|st|ws|us|uk|de|fr")
# 域名标签不允许带连字符，否则 abc-576-uncensored-nyap2p.com 会被当成一个大域名
DOMAIN = rf"(?:www\.)?(?:[a-z0-9]{{1,20}}\.)+(?:{TLDS})"

# www.xxx.la@abc-689 / xxx.com@abc-408
RE_AT_PREFIX = re.compile(rf"^{DOMAIN}@+", re.I)
# 【www.xxx.com】abc-689 / [xxx.com]abc-408
RE_BRACKET_AD = re.compile(rf"^[\[\(（【]\s*{DOMAIN}\s*[\]\)）】]+", re.I)
# abc-150-uncensored-nyap2p.com / abc-689_www.xxx.la
RE_INNER_DOMAIN = re.compile(rf"[-_. ]{{1,4}}{DOMAIN}(?=$|[-_.  ])", re.I)

# ------------------------------------------------------- 可选：站点水印标签
TAG_WORDS = (r"(?:uncensored|decensored|restored|repack|leak(?:ed)?|"
             r"fhd|uhd|hd|sd|hq|4k|8k|2160p|1080p|720p|h264|h265|"
             r"x264|x265|hevc|avc|aac|hhd800|nyaa|nyap2p|ltx|wm)")
RE_TAIL_WORD = re.compile(rf"[-_. ]{{1,4}}{TAG_WORDS}$", re.I)
# 常见的单字母/双字母后缀：-C、-UC、_U、-LE
RE_TAIL_SHORT = re.compile(r"[-_. ]{1,4}(?:UC|CH|LE|C|U)$")
# abc-561UC
RE_TAIL_GLUED = re.compile(r"(?<=\d)(?:UC|CH)$")

RE_MULTI_SEP = re.compile(r"(?<=\S)[ _]{2,}(?=\S)")
RE_EDGE_JUNK = re.compile(r"^[-_.  +\]]+|[-_.  +\[]+$")


def clean_stem(stem: str, *, strip_tags: bool = False,
               tidy_space: bool = False) -> str:
    """返回去掉网址（及可选站点标签）后的文件名主干。

    没改动就原样返回，避免动到无关文件（比如仅仅尾部多个空格）。
    """
    name = stem
    changed = False

    # 1) 反复剥掉开头的 域名@ / [域名] 广告
    while True:
        before = name
        name = RE_AT_PREFIX.sub("", name)
        name = RE_BRACKET_AD.sub("", name)
        if name == before:
            break
        changed = True
        name = name.lstrip(" _-+")

    # 2) 去掉夹在名字里的域名残渣（如 -uncensored-xxx.com）
    stripped = RE_INNER_DOMAIN.sub("", name)
    if stripped != name:
        changed = True
        name = stripped

    # 3) 可选：反复剥掉尾部的水印标签
    if strip_tags:
        for _ in range(8):
            before = name
            name = RE_TAIL_WORD.sub("", name)
            name = RE_TAIL_SHORT.sub("", name)
            name = RE_TAIL_GLUED.sub("", name)
            if name == before:
                break
            changed = True

    if not changed and not tidy_space:
        return stem

    # 4) 收尾整理
    name = RE_MULTI_SEP.sub(" ", name)
    name = RE_EDGE_JUNK.sub("", name)
    return name.strip()


# --------------------------------------------------------------- 目录过滤
SKIP_PARTS = {
    "$recycle.bin", "system volume information", "$winreagent",
    "windows", "program files", "program files (x86)", "programdata",
    "appdata", "$sysreset", "recovery", "windows.old",
}


def should_skip(path: Path) -> bool:
    parts = [p.lower() for p in path.parts]
    return any(p in SKIP_PARTS for p in parts)


SIZE_UNITS = {"": 1, "b": 1, "k": 1024, "kb": 1024, "m": 1024 ** 2,
              "mb": 1024 ** 2, "g": 1024 ** 3, "gb": 1024 ** 3,
              "t": 1024 ** 4, "tb": 1024 ** 4}


def parse_size(text: str) -> int:
    """把 800M / 800mb / 1.5G / 1048576 这类写法解析成字节数。"""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kmgt]?b?)?\s*", text, re.I)
    if not m:
        raise argparse.ArgumentTypeError(f"无法识别的大小: {text}")
    value = float(m.group(1))
    unit = (m.group(2) or "").lower()
    return int(value * SIZE_UNITS[unit])


def build_query(args: argparse.Namespace, min_bytes: int) -> str:
    # Everything 的 ext: 多扩展名用分号分隔
    ext = args.ext.replace(",", ";")
    query = f"ext:{ext}"
    if args.path and args.path.strip() not in ("*", "all"):
        # Everything 语法：引号包住路径表示“该路径下”；"*" 表示不限路径
        query = f'"{Path(args.path)}" ' + query
    if min_bytes > 0:
        query += f" size:>={min_bytes // 1024 // 1024}mb"
    return query


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(
        description="用 Everything 索引查找视频文件并清理文件名中的广告网址")
    parser.add_argument("--ext", default="mp4",
                        help="扩展名，多个用分号/逗号分隔，默认 mp4")
    parser.add_argument("--path", default="E:\\迅雷下载",
                        help="只处理该目录（Everything 路径语法），传 * 或 all 表示不限路径")
    parser.add_argument("--min-size", default="800m", type=parse_size,
                        help="只处理大于等于该大小的文件，如 800M / 1.5G")
    parser.add_argument("--strip-tags", action="store_true",
                        help="额外去掉 LTX / restored / uncensored / -C / -UC 等水印标签")
    parser.add_argument("--tidy-space", action="store_true",
                        help="顺手修掉文件名尾部空格、多余空格（默认不动无关文件）")
    parser.add_argument("--apply", action="store_true",
                        help="真正执行重命名；EXE 无参数启动时自动启用")
    parser.add_argument("--number-on-conflict", action="store_true",
                        help="目标文件已存在时自动加 (2)(3) 序号，默认跳过")
    parser.add_argument("--dll", default=str(DEFAULT_DLL),
                        help="Everything64.dll 路径")
    argv = sys.argv[1:]
    if getattr(sys, "frozen", False) and not argv:
        argv = ["--apply"]
    args = parser.parse_args(argv)

    try:
        ev = Everything(args.dll)
        found = ev.search(build_query(args, args.min_size or 0))
    except (EverythingError, FileNotFoundError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1

    if not found:
        print(f"没有搜到 {args.ext} 文件")
        return 0

    min_bytes = args.min_size or 0
    plan: list[tuple[Path, Path]] = []
    conflicts: list[tuple[Path, Path]] = []
    skipped_size = 0
    for raw in found:
        src = Path(raw)
        if should_skip(src):
            continue
        if min_bytes:
            try:
                if src.stat().st_size < min_bytes:
                    skipped_size += 1
                    continue
            except OSError:
                continue
        new_stem = clean_stem(src.stem, strip_tags=args.strip_tags,
                              tidy_space=args.tidy_space)
        if not new_stem or new_stem == src.stem:
            continue
        dst = src.with_name(new_stem + src.suffix)
        if dst.exists():
            conflicts.append((src, dst))
            continue
        plan.append((src, dst))

    print(f"Everything 命中 {len(found)} 个文件，待改名 {len(plan)} 个，"
          f"冲突 {len(conflicts)} 个"
          + (f"，小于 {min_bytes / 1024 / 1024:.0f}MB 跳过 {skipped_size} 个"
             if min_bytes else "") + "\n")

    for src, dst in plan:
        print(f"  {src.name}\n    -> {dst.name}")

    for src, dst in conflicts:
        print(f"  [冲突] {src.name}\n    -> {dst.name}（已存在，跳过）")

    if not args.apply:
        print("\n预览模式，未做任何改动。确认无误后加 --apply 执行。")
        return 0

    if not plan:
        print("\n没有需要改名的文件。")
        return 0

    app_dir = (Path(sys.executable).resolve().parent
               if getattr(sys, "frozen", False)
               else Path(__file__).resolve().parent)
    log_path = app_dir / "rename_log.csv"
    errors = 0
    done = 0
    with log_path.open("a", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        for src, dst in plan:
            target = dst
            if target.exists() and args.number_on_conflict:
                n = 2
                while target.exists():
                    target = dst.with_name(f"{dst.stem}({n}){dst.suffix}")
                    n += 1
            try:
                src.rename(target)
            except OSError as exc:
                errors += 1
                print(f"  [失败] {src.name}: {exc}", file=sys.stderr)
                continue
            done += 1
            writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), src, target])

    print(f"\n完成：成功 {done} 个，失败 {errors} 个，日志 {log_path}")
    return 0 if errors == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
