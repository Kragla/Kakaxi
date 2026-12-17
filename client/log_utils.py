import datetime
import sys
import os


def _enable_windows_ansi() -> bool:
    """开启 Windows 控制台的 ANSI 转义解析 (VT 模式), 成功返回 True"""
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        ENABLE_PROCESSED_OUTPUT = 0x0001          # 正确处理 \r\n 等控制字符
        ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004  # 解析 ANSI 颜色序列
        ok = False
        for handle_id in (-11, -12):  # stdout, stderr
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                new_mode = mode.value | ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING
                if kernel32.SetConsoleMode(handle, new_mode):
                    ok = True
        return ok
    except Exception:
        return False


# 颜色仅在「输出是终端 且 VT 模式开启成功」时启用,
# 重定向到文件/管道或旧控制台不支持时自动降级为纯文本
_COLOR_ENABLED = (
    hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
    and _enable_windows_ansi()
)


CYAN = "\033[96m"
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
GRAY = "\033[90m"
RESET = "\033[0m"

# 日志级别
LOG_LEVELS = {
    'DEBU': 0,
    'INFO': 1,
    'SUCC': 2,
    'WARN': 3,
    'ERRO': 4,
    'CRIT': 5,
}
# 级别颜色映射
LEVEL_COLORS = {
    'DEBU': GRAY,
    'INFO': CYAN,
    'SUCC': GREEN,
    'WARN': YELLOW,
    'ERRO': RED,
    'CRIT': RED,
}
# 级别状态图标
LEVEL_ICONS = {
    'DEBU': '🐞', 'INFO': 'ℹ️ ', 'SUCC': '✅',
    'WARN': '⚠️ ', 'ERRO': '❌', 'CRIT': '💥',
}
CURRENT_LOG_LEVEL = LOG_LEVELS['DEBU']  # 默认日志级别

# 判断 stdout 能否安全输出 emoji: 编码声明为 UTF-8 且实际可编码
# (某些宿主环境如远程任务执行器, 编码声明与实际不符, 故额外实测一次)
def _detect_unicode_ok() -> bool:
    enc = getattr(sys.stdout, 'encoding', '') or ''
    if enc.lower() not in ('utf-8', 'utf8'):
        return False
    try:
        '✅ℹ'.encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False

_UNICODE_OK = _detect_unicode_ok()

def cprint(msg, color):
    if _COLOR_ENABLED:
        _enable_windows_ansi()
        print(f"{color}{msg}{RESET}")
    else:
        print(f"{msg}")

def log(level, msg):
    """通用日志函数，包含时间戳和级别"""
    if LOG_LEVELS.get(level, 1) < CURRENT_LOG_LEVEL:
        return
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    level_color = LEVEL_COLORS.get(level, RESET)
    # 级别图标
    level_icon = LEVEL_ICONS.get(level, '') if _UNICODE_OK else ''
    cprint(f"[{timestamp} {level}] {level_icon} {msg}", level_color)


def debug(msg):
    log('DEBU', msg)

def info(msg):
    log('INFO', msg)

def success(msg):
    log('SUCC', msg)

def warning(msg):
    log('WARN', msg)

def error(msg):
    log('ERRO', msg)

def critical(msg):
    log('CRIT', msg)
