"""Everything SDK 轻量封装：用 Everything 的索引做文件搜索。

Everything 需在后台运行（它会自己维护 NTFS 索引）。
DLL 取自 Everything SDK：https://www.voidtools.com/Everything-SDK.zip
"""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

_RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DEFAULT_DLL = _RESOURCE_DIR / "sdk" / "sdk" / "dll" / "Everything64.dll"

# Everything_Query / 请求标志，见 include/Everything.h
EVERYTHING_REQUEST_FILE_NAME = 0x00000001
EVERYTHING_REQUEST_PATH = 0x00000002
EVERYTHING_REQUEST_FULL_PATH_AND_FILE_NAME = 0x00000004
EVERYTHING_REQUEST_SIZE = 0x00000010

EVERYTHING_OK = 0
ERROR_TEXT = {
    0: "OK",
    1: "内存不足",
    2: "Everything 客户端未运行",
    3: "注册窗口类失败",
    4: "创建监听窗口失败",
    5: "创建监听线程失败",
    9: "参数错误",
}


class EverythingError(RuntimeError):
    pass


class Everything:
    """封装 Everything64.dll 的阻塞式查询接口。"""

    def __init__(self, dll_path: str | Path = DEFAULT_DLL) -> None:
        dll_path = Path(dll_path)
        if not dll_path.is_file():
            raise FileNotFoundError(f"找不到 Everything SDK DLL: {dll_path}")
        self._dll = ctypes.WinDLL(str(dll_path))
        self._bind()

    def _bind(self) -> None:
        dll = self._dll
        dll.Everything_SetSearchW.argtypes = [ctypes.c_wchar_p]
        dll.Everything_SetSearchW.restype = None
        dll.Everything_SetRequestFlags.argtypes = [ctypes.c_uint32]
        dll.Everything_SetRequestFlags.restype = None
        dll.Everything_SetMatchPath.argtypes = [ctypes.c_int]
        dll.Everything_SetMatchPath.restype = None
        dll.Everything_SetMatchCase.argtypes = [ctypes.c_int]
        dll.Everything_SetMatchCase.restype = None
        dll.Everything_SetMax.argtypes = [ctypes.c_uint32]
        dll.Everything_SetMax.restype = None
        dll.Everything_QueryW.argtypes = [ctypes.c_int]
        dll.Everything_QueryW.restype = ctypes.c_int
        dll.Everything_GetNumResults.restype = ctypes.c_uint32
        dll.Everything_GetResultFullPathNameW.argtypes = [
            ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_uint32]
        dll.Everything_GetResultFullPathNameW.restype = ctypes.c_uint32
        dll.Everything_GetLastError.restype = ctypes.c_uint32

    def search(
        self,
        query: str,
        *,
        match_path: bool = False,
        match_case: bool = False,
        max_results: int = 0,
    ) -> list[str]:
        """执行 Everything 搜索语法，返回结果完整路径列表。"""
        dll = self._dll
        dll.Everything_SetSearchW(query)
        dll.Everything_SetRequestFlags(
            EVERYTHING_REQUEST_FILE_NAME
            | EVERYTHING_REQUEST_PATH
            | EVERYTHING_REQUEST_FULL_PATH_AND_FILE_NAME
            | EVERYTHING_REQUEST_SIZE
        )
        dll.Everything_SetMatchPath(1 if match_path else 0)
        dll.Everything_SetMatchCase(1 if match_case else 0)
        # SetMax(0) 表示一个结果都不要，这里用 0xFFFFFFFF 表示不限
        dll.Everything_SetMax(max_results if max_results > 0 else 0xFFFFFFFF)

        if not dll.Everything_QueryW(1):  # 1 = 阻塞等待结果
            code = dll.Everything_GetLastError()
            raise EverythingError(
                f"Everything 查询失败: {ERROR_TEXT.get(code, code)} (code={code})")

        buf = ctypes.create_unicode_buffer(32768)
        paths: list[str] = []
        for i in range(dll.Everything_GetNumResults()):
            if dll.Everything_GetResultFullPathNameW(i, buf, 32768):
                paths.append(buf.value)
        return paths
