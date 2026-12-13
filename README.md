# Everything 视频文件名清洗工具

借 Everything 的文件索引秒级找出视频，把文件名里的广告网址剥掉，只留干净番号。

```
www.xxx.la@abc-689_restored_LTX.mp4   ->  abc-689_restored_LTX.mp4
xxx.com@abc-209-U.mp4               ->  abc-209-U.mp4
abc-150-uncensored-xxx.com.mp4     ->  abc-150-uncensored.mp4
```

## 原理

不遍历磁盘，而是通过 Everything 官方 SDK（`Everything64.dll`）的 IPC 接口向后台运行的 Everything 要结果：

```
clean_mp4.py  ──ctypes──>  everything_sdk.py  ──>  Everything64.dll  ──IPC──>  Everything.exe（索引）
```

查询语法由脚本拼装（`ext:` + 路径引号 + `size:>=…`），命中结果在 Python 侧再做一次大小复核，然后按正则清洗文件名。

## 目录结构

```
clean_mp4.py          主脚本：参数解析、查询、清洗、预览/改名、写日志
everything_sdk.py     Everything64.dll 的 ctypes 封装（Everything 类）
requirements.txt      依赖说明（无第三方包，仅标准库）
sdk/sdk/dll/          Everything64.dll（运行必需）
rename_log.csv        改名明细，直接运行后生成
```

## 环境要求

- Windows 64 位，Python ≥ 3.9
- **Everything 客户端需在后台运行**（它维护索引，SDK 只是查询通道）
- `sdk/sdk/dll/Everything64.dll` 存在；缺失时从
  <https://www.voidtools.com/Everything-SDK.zip> 下载解压，或用 `--dll` 指向已有 DLL

无需 `pip install` 任何包。

## 用法

默认范围就是 `E:\迅雷下载` 下 ≥ 800MB 的 mp4，且**只预览不改名**：

```powershell
.\venv\Scripts\python.exe clean_mp4.py
```

确认无误后加 `--apply` 真正改名：

```powershell
.\venv\Scripts\python.exe clean_mp4.py --apply
```

### EXE 版

打包产物为 `dist\clean_mp4.exe`，无需安装 Python，`Everything64.dll` 已内置，但仍需保持 Everything 客户端在后台运行。

- **无参数双击 exe 等价于 `python clean_mp4.py --apply`，会直接改名。**
- 在终端传入参数时不会自动补 `--apply`，例如 `dist\clean_mp4.exe --path * --min-size 0` 仍为预览。
- `rename_log.csv` 写在 exe 所在目录，而不是临时解压目录。

### 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--path` | `E:\迅雷下载` | 限定目录（Everything 路径语法，带空格可加引号）；传 `*` 或 `all` 表示不限路径 |
| `--min-size` | `800m` | 只看 ≥ 该大小的文件，支持 `800M` / `1.5G` / 纯字节数 |
| `--ext` | `mp4` | 扩展名，多个用分号或逗号：`"mp4;mkv;wmv"` |
| `--strip-tags` | 关 | 连 `-LTX` `-UC` `-C` `_restored` `uncensored` 等站点/版本标签一起去掉，只留番号 |
| `--tidy-space` | 关 | 顺手修文件名尾部空格/连续空格（默认不碰无关文件） |
| `--apply` | 关 | 真正执行重命名 |
| `--number-on-conflict` | 关 | 目标名已存在时自动加 `(2)(3)`，默认跳过并标冲突 |
| `--dll` | `sdk/sdk/dll/Everything64.dll` | 自定义 SDK DLL 路径 |

### 常用组合

```powershell
# 全盘扫 mp4，只看预览（--path * 不限路径，--min-size 0 不限大小）
.\venv\Scripts\python.exe clean_mp4.py --path * --min-size 0

# 只留番号
.\venv\Scripts\python.exe clean_mp4.py --strip-tags

# 换目录、放低大小门槛
.\venv\Scripts\python.exe clean_mp4.py --path "D:\" --min-size 300M --apply
```

> 注意：PowerShell 会丢弃传给原生程序的空字符串参数，所以“不限路径”用 `--path *`，不要用 `--path ""`。

## 清洗规则

默认（安全档）只删网址，其余字符一律保留：

1. 开头广告前缀：`域名@`、`[域名]`、`【域名】`，可多层叠加，循环剥离
2. 名字中残留的域名：`-xxx.com`、`_www.xxx.cc` 等
3. 域名只认 TLD 白名单（com / la / me / xyz / cc / tv / life …），且标签内不允许连字符——否则 `abc-576-xxx.com` 这种会被整体误判成域名，删成 `abc`（已修复并验证）

加 `--strip-tags` 后才继续删尾部水印：`uncensored` / `restored` / `ltx` / `wm` / `1080p` / `h265` 等词，以及 `-C` `-UC` `-U` `-LE` 短标签和粘连写法（`abc-561UC`）。

未被替换的文件名原样返回，所以 `S03E01 .mp4` 这类尾部空格不会因为一次扫网址被顺带改动。

## 日志与回滚

每次成功改名追加一行到 `rename_log.csv`：`时间, 原路径, 新路径`。要回滚就按日志反着改：

```powershell
Import-Csv rename_log.csv -Header Time,Old,New | ForEach-Object {
    if (Test-Path -LiteralPath $_.New) { Rename-Item -LiteralPath $_.New -NewName (Split-Path $_.Old -Leaf) }
}
```

## 排查

| 现象 | 原因 / 处理 |
|---|---|
| `Everything 查询失败: Everything 客户端未运行 (code=2)` | 先启动 Everything，等索引加载完 |
| `找不到 Everything SDK DLL` | 解压 SDK 到 `sdk/`，或用 `--dll` 指定路径 |
| 命中数明显偏少 | Everything 索引未含该磁盘，去「工具 → 选项 → 索引 → 文件夹」添加 |
| 改名报「拒绝访问」 | 文件被迅雷/播放器占用，或目录需要管理员权限；关闭占用进程后重试 |
| 输出中文乱码 | 是 PowerShell 管道编码问题，直接运行不看管道（`\| Select-String`）即可正常 |

## 说明

- 默认跳过回收站、`Windows`、`Program Files`、`AppData` 等系统目录，避免误改系统文件
- 改名不可逆（除按日志还原），所以 Python 脚本默认永远是预览模式；EXE 无参数双击会直接执行改名
