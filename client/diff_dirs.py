"""
diff_dirs - 对比两个目录的差异 (支持本地 vs 本地、本地 vs 远程、远程 vs 远程)

===================== 命令行用法 =====================

    # 本地 vs 本地
    python diff_dirs.py D:/project/v1 D:/project/v2

    # 本地 vs 远程 (SSH 格式: [user@]host[:port]:path)
    python diff_dirs.py D:/publish root@192.168.1.229:/home/web/app

    # 远程 vs 远程
    python diff_dirs.py root@10.0.0.1:/app root@10.0.0.2:/app

    # 指定 SSH 端口 (默认 22)
    python diff_dirs.py D:/publish root@192.168.1.229:2222:/home/web/app

    # 显示相同文件
    python diff_dirs.py D:/v1 D:/v2 --show-same

===================== 作为模块引用 =====================

    from diff_dirs import diff_directories, DiffResult

    # --- 基本用法: 传入两个目录字符串, 打印并返回差异数 ---
    diff_count = diff_directories("D:/publish", "root@192.168.1.229:/home/web/app")
    # diff_count: 0 = 完全一致, >0 = 有差异

    # --- 静默模式: 不打印日志, 只获取结构化结果 ---
    result = diff_directories(
        "D:/publish",
        "root@192.168.1.229:/home/web/app",
        quiet=True,           # 不打印任何内容
    )
    # result 是 DiffResult 对象:
    #   result.only_a      -> ["仅存在于A的相对路径", ...]
    #   result.only_b      -> ["仅存在于B的相对路径", ...]
    #   result.diff         -> ["内容不同的相对路径", ...]
    #   result.same         -> ["内容相同的相对路径", ...]
    #   result.has_diff     -> bool, 是否有任何差异
    #   result.diff_count   -> int, 差异文件总数

    if result.has_diff:
        print(f"发现 {result.diff_count} 处差异")
        for f in result.only_a:
            print(f"  本地多余: {f}")
        for f in result.only_b:
            print(f"  远程多余: {f}")
        for f in result.diff:
            print(f"  内容不同: {f}")

    # --- 单独使用扫描/解析函数 ---
    from diff_dirs import parse_dir_spec, scan_local, scan_remote

    is_remote, info = parse_dir_spec("root@192.168.1.229:/home/web/app")
    if is_remote:
        files = scan_remote(**info)   # -> {"index.html": "sha256...", ...}
    else:
        files = scan_local(info)      # -> {"相对路径": "sha256...", ...}

===================== 远程目录格式说明 =====================

    [user@]host[:port]:path

    示例:
        root@192.168.1.229:/home/web/app         # 默认端口 22
        root@192.168.1.229:2222:/home/web/app    # 指定端口 2222
        192.168.1.229:/home/web/app              # 省略用户名, 默认 root

    要求远程服务器已配置 SSH 免密登录, 并安装有 find 和 sha256sum (标准 Linux 发行版自带)

===================== 输出格式 =====================

    [A only]   仅存在于 A 的文件 (红色)
    [B only]   仅存在于 B 的文件 (绿色)
    [DIFF]     两边都有但内容不同的文件 (黄色)
    [SAME]     两边内容完全相同 (灰色, 默认隐藏, 加 --show-same 显示)

===================== 退出码 =====================

    0  两目录完全一致
    1  存在差异
    2  运行错误 (SSH 连接失败、目录不存在等)
"""

import os
import re
import sys
import hashlib
import argparse
import subprocess
from pathlib import Path

# ==================== Colors ====================

def _enable_windows_ansi():
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0005)
        return True
    except Exception:
        return False

_COLOR = hasattr(sys.stdout, "isatty") and sys.stdout.isatty() and _enable_windows_ansi()

CYAN    = "\033[96m" if _COLOR else ""
GREEN   = "\033[92m" if _COLOR else ""
RED     = "\033[91m" if _COLOR else ""
YELLOW  = "\033[93m" if _COLOR else ""
GRAY    = "\033[90m" if _COLOR else ""
RESET   = "\033[0m"  if _COLOR else ""

# ==================== Remote SSH support ====================

# 解析格式: [user@]host[:port]:path
_REMOTE_RE = re.compile(
    r"^(?:(?P<user>[^@]+)@)?(?P<host>[^:]+):(?:(?P<port>\d+):)?(?P<path>.+)$"
)

def parse_dir_spec(spec: str):
    """
    解析目录参数, 返回 (is_remote, info)
    - 本地:  (False, Path)
    - 远程:  (True, {user, host, port, path})
    """
    m = _REMOTE_RE.match(spec)
    if m and not Path(spec).exists():
        # 只有当本地不存在同名路径时才当远程解析, 避免 Windows 盘符 D: 被误判
        return True, {
            "user": m.group("user") or "root",
            "host": m.group("host"),
            "port": int(m.group("port") or 22),
            "path": m.group("path"),
        }
    return False, Path(spec).resolve()

def _ssh_run(user, host, port, command) -> str:
    """运行 SSH 命令并返回 stdout (强制 UTF-8 解码, 适配远程 Linux 输出)"""
    result = subprocess.run(
        ["ssh", "-p", str(port), f"{user}@{host}", command],
        capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False
    )
    if _COLOR:
        _enable_windows_ansi()
    if result.returncode != 0:
        raise RuntimeError(
            f"SSH failed ({user}@{host}:{port}): {result.stderr.strip()}"
        )
    return result.stdout

def scan_remote(user: str, host: str, port: int, path: str) -> dict:
    """
    通过 SSH 在远程主机执行 find + sha256sum, 返回 {相对路径: sha256}
    要求远程服务器安装有 find 和 sha256sum (Linux 标配)
    """
    path = path.rstrip("/")
    # find 列出所有文件, 然后 sha256sum 计算哈希
    cmd = (
        f"cd '{path}' && "
        "find . -type f -print0 | xargs -0 sha256sum 2>/dev/null"
    )
    output = _ssh_run(user, host, port, cmd)
    files = {}
    for line in output.strip().splitlines():
        if not line:
            continue
        # sha256sum 输出格式: hash  ./relative/path
        parts = line.split(None, 1)
        if len(parts) == 2:
            digest = parts[0]
            rel = parts[1].lstrip("./")  # 去掉 ./ 前缀
            if rel:
                files[rel] = digest
    return files

# ==================== Core ====================

def sha256_of(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def scan_local(base: Path) -> dict:
    """扫描本地目录, 返回 {相对路径(posix): sha256}"""
    files = {}
    for p in base.rglob("*"):
        if p.is_file():
            rel = p.relative_to(base).as_posix()
            files[rel] = sha256_of(p)
    return files

# ==================== Result ====================

class DiffResult:
    """对比结果, 便于代码中编程使用"""

    def __init__(self, only_a: list, only_b: list, diff: list, same: list,
                 label_a: str = "", label_b: str = ""):
        self.only_a = only_a      # 仅存在于 A 的文件列表
        self.only_b = only_b      # 仅存在于 B 的文件列表
        self.diff = diff          # 两边都有但内容不同的文件列表
        self.same = same          # 两边内容完全相同的文件列表
        self.label_a = label_a
        self.label_b = label_b

    @property
    def has_diff(self) -> bool:
        """是否存在任何差异"""
        return bool(self.only_a or self.only_b or self.diff)

    @property
    def diff_count(self) -> int:
        """差异文件总数"""
        return len(self.only_a) + len(self.only_b) + len(self.diff)

    def __repr__(self):
        return (f"DiffResult(only_a={len(self.only_a)}, only_b={len(self.only_b)}, "
                f"diff={len(self.diff)}, same={len(self.same)})")

def diff_directories(spec_a: str, spec_b: str, show_same: bool = False,
                     quiet: bool = False) -> "DiffResult":
    """
    对比两个目录, 返回 DiffResult 对象.

    :param spec_a:    目录 A (本地路径或 SSH 远程格式)
    :param spec_b:    目录 B (本地路径或 SSH 远程格式)
    :param show_same: 打印时是否显示内容相同的文件
    :param quiet:     静默模式, 不打印任何内容, 只返回结果
    :return:          DiffResult 对象
    """
    is_remote_a, info_a = parse_dir_spec(spec_a)
    is_remote_b, info_b = parse_dir_spec(spec_b)

    # 扫描 A
    if not quiet:
        print(f"\n{CYAN}Scanning A:{RESET} {spec_a} ...")
    if is_remote_a:
        files_a = scan_remote(**info_a)
        label_a = f"{info_a['user']}@{info_a['host']}:{info_a['path']}"
    else:
        if not info_a.is_dir():
            raise RuntimeError(f"A 不是有效目录: {info_a}")
        files_a = scan_local(info_a)
        label_a = str(info_a)

    # 扫描 B
    if not quiet:
        print(f"{CYAN}Scanning B:{RESET} {spec_b} ...")
    if is_remote_b:
        files_b = scan_remote(**info_b)
        label_b = f"{info_b['user']}@{info_b['host']}:{info_b['path']}"
    else:
        if not info_b.is_dir():
            raise RuntimeError(f"B 不是有效目录: {info_b}")
        files_b = scan_local(info_b)
        label_b = str(info_b)

    # 对比
    all_keys = sorted(set(files_a) | set(files_b))
    only_a = []
    only_b = []
    diff = []
    same = []

    for key in all_keys:
        in_a = key in files_a
        in_b = key in files_b
        if in_a and not in_b:
            only_a.append(key)
        elif in_b and not in_a:
            only_b.append(key)
        else:
            if files_a[key] != files_b[key]:
                diff.append(key)
            else:
                same.append(key)

    # 构建结果对象
    result = DiffResult(only_a, only_b, diff, same, label_a, label_b)

    # ---- 打印结果 ----
    if not quiet:
        print(f"\n{CYAN}Directory A:{RESET} {label_a}")
        print(f"{CYAN}Directory B:{RESET} {label_b}")
        print()

        if only_a:
            print(f"{RED}[A only] {len(only_a)} file(s) — 仅存在于 A:{RESET}")
            for name in only_a:
                print(f"  {RED}-{RESET} {name}")
            print()

        if only_b:
            print(f"{GREEN}[B only] {len(only_b)} file(s) — 仅存在于 B:{RESET}")
            for name in only_b:
                print(f"  {GREEN}+{RESET} {name}")
            print()

        if diff:
            print(f"{YELLOW}[DIFF] {len(diff)} file(s) — 内容不同:{RESET}")
            for name in diff:
                print(f"  {YELLOW}~{RESET} {name}")
            print()

        if show_same and same:
            print(f"{GRAY}[SAME] {len(same)} file(s) — 内容完全相同:{RESET}")
            for name in same:
                print(f"  {GRAY}={RESET} {name}")
            print()

        # 汇总
        print(f"{CYAN}{'─' * 40}{RESET}")
        print(f"  总文件数:  A={len(files_a)}, B={len(files_b)}")
        print(f"  仅在 A:    {RED}{len(only_a)}{RESET}")
        print(f"  仅在 B:    {GREEN}{len(only_b)}{RESET}")
        print(f"  内容不同:  {YELLOW}{len(diff)}{RESET}")
        print(f"  完全相同:  {GRAY}{len(same)}{RESET}")
        print()

        if not result.has_diff:
            print(f"{GREEN}两个目录完全一致。{RESET}")

    return result

# ==================== CLI ====================

def main():
    parser = argparse.ArgumentParser(
        description="对比两个目录的文件差异 (支持本地和远程 SSH 目录)",
        epilog="远程目录格式: [user@]host[:port]:path  例: root@192.168.1.229:22:/home/web/app"
    )
    parser.add_argument("dir_a", help="目录 A (本地路径或 SSH 远程路径)")
    parser.add_argument("dir_b", help="目录 B (本地路径或 SSH 远程路径)")
    parser.add_argument("--show-same", action="store_true", help="也显示内容相同的文件")
    args = parser.parse_args()

    try:
        result = diff_directories(args.dir_a, args.dir_b, show_same=args.show_same)
    except RuntimeError as e:
        print(f"{RED}错误: {e}{RESET}", file=sys.stderr)
        sys.exit(2)
    sys.exit(1 if result.has_diff else 0)


if __name__ == "__main__":
    main()
