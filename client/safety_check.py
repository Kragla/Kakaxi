# -*- coding: utf-8 -*-
"""
命令安全检查模块: 检测命令中针对系统目录的危险删除操作。

对命令文本做静态分析:
  - 按 ; && || | 换行切分命令段, 逐段检测
  - 识别删除命令(rm/rmdir/unlink/del/erase/rd)的路径参数
  - 路径归一化(反斜杠/尾部通配符/大小写/.. 折叠)后与系统路径黑名单比对
  - 跟踪 cd 上下文, 拦截 "cd /etc && rm -rf *" 类组合
  - 只检查形似文件系统路径的参数, 不误伤 docker rm 容器名等操作

用法(作为模块):
    from safety_check import check_command_safety
    check_command_safety('rm -rf /home/administrator/web/app/', 'sync_after[1]')  # 通过
    check_command_safety('rm -rf /', 'sync_after[1]')                             # 抛 ValueError

用法(命令行):
    python safety_check.py "rm -rf /etc"     # 退出码 1 = 危险, 0 = 安全
"""
import re
import sys
import posixpath

# 系统路径黑名单: 严禁对这些路径执行删除操作
FORBIDDEN_DELETE_PATHS = {
    '/', '/bin', '/boot', '/dev', '/etc', '/lib', '/lib64', '/proc', '/root',
    '/sbin', '/sys', '/usr', '/var', '/home', '/home/administrator',
    '/tmp', '/opt', '/mnt', '/media',
    'c:/', 'c:/windows', 'c:/program files', 'c:/program files (x86)', 'c:/users',
}

# 删除命令关键字
_DELETE_CMD_RE = re.compile(r'\b(rm|rmdir|unlink|del|erase|rd)\b', re.IGNORECASE)
# 命令段分隔符: ; && || | 及换行, 每段视为一条独立命令
_SEG_SPLIT_RE = re.compile(r'\n|;|\|\||&&|\|')
# 形似文件系统路径: / 或 ~/ 或 ./ 或 ../ 开头, 或 Windows 盘符
_PATH_LIKE_RE = re.compile(r'^(/|~/|\./|\.\./|[a-zA-Z]:[\\/])')


def _normalize_path(p: str) -> str:
    """归一化路径用于黑名单比对: 反斜杠转正斜杠、去尾部通配符、规范化、转小写"""
    p = p.replace('\\', '/')
    # 去尾部通配符和斜杠, 但保留根路径 '/'
    body = p.rstrip('*').rstrip('/')
    if not body:
        return '/' if p.startswith('/') else p.lower()
    return posixpath.normpath(body).lower()


def _is_forbidden(norm_path: str) -> bool:
    """归一化后的路径是否命中黑名单(含过短的绝对路径兼容判断)"""
    return norm_path in FORBIDDEN_DELETE_PATHS or (norm_path.startswith('/') and len(norm_path) <= 3)


def check_command_safety(command: str, step_desc: str = '') -> None:
    """检查命令中是否包含针对系统目录的危险删除操作, 危险时抛出 ValueError

    :param command:   待检查的命令文本(可含多行/分号分隔的多条命令)
    :param step_desc: 步骤描述, 仅用于错误信息定位(如 'sync_after[2]')
    """
    current_dir = None   # 跨命令段跟踪 cd 切换的工作目录
    for seg in _SEG_SPLIT_RE.split(command or ''):
        seg = seg.strip()
        if not seg:
            continue
        cd_m = re.fullmatch(r'cd\s+(\S+)', seg)
        if cd_m:
            current_dir = cd_m.group(1)
            continue
        if not _DELETE_CMD_RE.search(seg):
            continue
        tokens = seg.split()
        for i, tok in enumerate(tokens):
            if not _DELETE_CMD_RE.fullmatch(tok):
                continue
            # 删除命令之后的非选项参数视为删除目标
            for arg in tokens[i + 1:]:
                if arg.startswith('-') or re.fullmatch(r'/[a-zA-Z]{1,2}:?', arg):
                    continue    # 选项参数(如 -rf, rd 的 /s /q)
                if arg in ('*', '.') or arg.startswith(('./', '.\\')):
                    # 裸通配符/相对路径: 有 cd 上下文时拼接工作目录后检查
                    if current_dir and _PATH_LIKE_RE.match(current_dir):
                        joined = posixpath.join(current_dir.replace('\\', '/'), arg.replace('\\', '/'))
                        if _is_forbidden(_normalize_path(joined)):
                            raise ValueError(
                                f"检测到危险删除操作 [{step_desc}]: 命令段 '{seg}' 在工作目录 '{current_dir}' 下删除 '{arg}' 命中系统路径黑名单")
                    continue
                if not _PATH_LIKE_RE.match(arg):
                    continue    # 非文件路径(如 docker 容器名), 不检查
                if _is_forbidden(_normalize_path(arg)):
                    raise ValueError(
                        f"检测到危险删除操作 [{step_desc}]: 命令段 '{seg}' 的目标 '{arg}' 命中系统路径黑名单")


def main():
    """命令行入口: python safety_check.py <命令...>"""
    if len(sys.argv) < 2:
        print("用法: python safety_check.py \"<要检查的命令>\"")
        sys.exit(2)
    command = ' '.join(sys.argv[1:])
    try:
        check_command_safety(command, 'cli')
    except ValueError as e:
        print(f"不安全: {e}")
        sys.exit(1)
    print("安全: 未发现危险的系统目录删除操作")


if __name__ == '__main__':
    main()
