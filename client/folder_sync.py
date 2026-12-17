"""
folder_sync - 通用的「本地目录 -> 远程目录」增量同步模块

基于 SSH/SCP + SHA256 哈希清单实现:
- 只上传新增/内容变化的文件 (打包成 tar.gz 一次性传输,
  tar 原生支持 UTF-8 文件名, 中文文件名不会乱码)
- 自动删除远程端已不存在于本地的文件, 并清理空目录
- 清单在调用 commit() 时才落盘, 便于调用方在后续步骤
  (如重启服务) 成功后再确认本次同步

用法示例:
    from folder_sync import FolderSync

    sync = FolderSync(
        local_dir="D:/some/publish",
        remote_host="192.168.1.229",
        remote_dir="/home/administrator/web/myapp/",
        ssh_user="root",
        ssh_port=22,
        manifest_file="D:/some/deploy_manifest.json",
    )
    result = sync.sync()
    if not result.has_changes:
        print("nothing to do")
    else:
        ...  # 做部署后续动作 (重启容器等)
        sync.commit()  # 全部成功后保存清单
"""

import os
import json
import shlex
import hashlib
import fnmatch
import tempfile
import subprocess
import tarfile
from pathlib import Path
from dataclasses import dataclass, field

# ==================== Colors ====================
from log_utils import cprint, GREEN, RED, YELLOW, GRAY


# ==================== Result ====================

@dataclass
class SyncResult:
    changed_files: list = field(default_factory=list)
    removed_files: list = field(default_factory=list)
    full_deploy: bool = False

    @property
    def has_changes(self) -> bool:
        return bool(self.changed_files or self.removed_files)

# ==================== FolderSync ====================

class FolderSync:
    def __init__(
        self,
        local_dir: str,
        remote_host: str,
        remote_dir: str,
        ssh_user: str = "root",
        ssh_port: int = 22,
        manifest_file: str = None,
        exclude: list = None,
        verbose: bool = True,
    ):
        """
        :param local_dir:     本地源目录
        :param remote_host:   远程主机 IP/域名
        :param remote_dir:    远程目标目录 (建议以 / 结尾)
        :param ssh_user:      SSH 用户名
        :param ssh_port:      SSH 端口
        :param manifest_file: 哈希清单路径; 默认放在 local_dir 同级
                              (<local_dir>.sync_manifest.json), 避免被自身扫描到
        :param exclude:       fnmatch 通配符列表, 匹配相对路径则跳过,
                              如 ["*.pdb", "logs/*"]
        :param verbose:       是否打印过程日志
        """
        self.local_dir = Path(local_dir)
        self.remote_host = remote_host
        self.remote_dir = remote_dir if remote_dir.endswith("/") else remote_dir + "/"
        self.ssh_user = ssh_user
        self.ssh_port = ssh_port
        default_manifest = str(self.local_dir).rstrip("/\\") + ".sync_manifest.json"
        self.manifest_file = manifest_file or default_manifest
        self.exclude = exclude or []
        self.verbose = verbose
        self._pending_manifest = None

    # ---------- 对外主流程 ----------

    def sync(self, force_full: bool = False) -> SyncResult:
        """对比清单并同步差异到远程, 返回 SyncResult; 成功后需调用 commit() 保存清单
        :param force_full: 强制全量上传所有文件(适用于前端构建产物等需要每次完整替换的场景,
                           仍会依据上次清单清理远程已移除的文件)
        """
        if not self.local_dir.is_dir():
            raise FileNotFoundError(f"Local dir not found: {self.local_dir}")

        current = self._build_manifest()
        last = self._load_manifest()

        result = SyncResult()
        if not last:
            self._log("No previous manifest, FULL sync", YELLOW)
            result.full_deploy = True
            result.changed_files = sorted(current.keys())
        else:
            result.changed_files = sorted(
                name for name, digest in current.items()
                if last.get(name) != digest
            )
            result.removed_files = sorted(set(last) - set(current))
            if force_full:
                self._log("force_full=True, upload ALL files", YELLOW)
                result.changed_files = sorted(current.keys())
        if not result.has_changes:
            self._log("No file changed, nothing to sync", YELLOW)
            return result

        # 确保远程目录存在 (首次同步时自动创建, mkdir -p 幂等)
        self.ssh(f"mkdir -p {shlex.quote(self.remote_dir)}")

        if result.removed_files:
            self._log(f"Removed files (will delete on remote): {len(result.removed_files)}", YELLOW)
            for name in result.removed_files:
                self._log(f"  - {name}", GRAY)
            self._delete_remote(result.removed_files)

        if result.changed_files:
            self._log(f"Changed/new files: {len(result.changed_files)}", GRAY)
            for name in result.changed_files:
                self._log(f"  + {name}", GRAY)
            self._upload_changed(result.changed_files)

        self._pending_manifest = current
        return result

    def commit(self):
        """保存本次同步后的清单; 应在调用方后续步骤全部成功后调用"""
        if self._pending_manifest is None:
            return
        with open(self.manifest_file, "w", encoding="utf-8") as f:
            json.dump(self._pending_manifest, f, indent=2, ensure_ascii=False)
        self._log(f"Manifest saved -> {self.manifest_file}", GRAY)
        self._pending_manifest = None

    # ---------- 内部: 清单 ----------

    def _build_manifest(self) -> dict:
        manifest_path = Path(self.manifest_file).resolve()
        manifest = {}
        for file_path in self.local_dir.rglob("*"):
            if not file_path.is_file():
                continue

            # 清单文件若放在 local_dir 内, 自动排除, 避免自身被同步
            if file_path.resolve() == manifest_path:
                continue
            arcname = file_path.relative_to(self.local_dir).as_posix()
            if self._is_excluded(arcname):
                continue
            manifest[arcname] = self._sha256(file_path)
        return manifest

    def _load_manifest(self) -> dict:
        if not os.path.exists(self.manifest_file):
            return {}
        try:
            with open(self.manifest_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            self._log("Manifest corrupted, fallback to full sync", YELLOW)
            return {}

    def _is_excluded(self, arcname: str) -> bool:
        return any(fnmatch.fnmatch(arcname, pattern) for pattern in self.exclude)

    @staticmethod
    def _sha256(file_path: Path) -> str:
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    # ---------- 内部: 远程操作 ----------

    def _run(self, args: list):
        """运行子进程, 返回 returncode; 子进程退出后恢复控制台 VT 模式"""
        result = subprocess.run(args, shell=False)
        # Windows 上子进程 (ssh/scp) 退出时会重置控制台模式导致 ANSI 颜色失效
        # if _COLOR_ENABLED:
        #     _enable_windows_ansi()
        return result.returncode

    def ssh(self, command: str):
        """在远程主机执行命令, 失败抛 RuntimeError (也可供调用方复用)"""
        rc = self._run(
            ["ssh", "-p", str(self.ssh_port),
             f"{self.ssh_user}@{self.remote_host}", command]
        )
        if rc != 0:
            raise RuntimeError(f"SSH command failed: {command}")

    def _scp(self, local_file: str, remote_path: str):
        rc = self._run(
            ["scp", "-P", str(self.ssh_port), local_file,
             f"{self.ssh_user}@{self.remote_host}:{remote_path}"]
        )
        if rc != 0:
            raise RuntimeError(f"SCP upload failed: {local_file}")

    def _upload_changed(self, changed_files: list):
        """打 tar.gz -> scp 上传 -> 远程解压覆盖 (tar 原生 UTF-8 文件名, 中文不乱码)"""
        tar_name = "__folder_sync_upload.tar.gz"
        fd, tar_path = tempfile.mkstemp(suffix=".tar.gz")
        os.close(fd)
        try:
            with tarfile.open(tar_path, "w:gz") as tf:
                for arcname in changed_files:
                    tf.add(self.local_dir / arcname, arcname)

            size_mb = os.path.getsize(tar_path) / (1024 * 1024)
            self._log(f"Tar.gz OK ({size_mb:.2f} MB), uploading...", GREEN)

            self._scp(tar_path, f"{self.remote_dir}{tar_name}")
            self.ssh(
                f"cd {shlex.quote(self.remote_dir)} && "
                f"tar -xzf {shlex.quote(tar_name)} && "
                f"rm -f {shlex.quote(tar_name)}"
            )
            self._log("Upload & extract done", GREEN)
        finally:
            if os.path.exists(tar_path):
                os.remove(tar_path)

    def _delete_remote(self, removed_files: list):
        """在远程删除本地已移除的文件, 并清理空目录"""
        safe_files = [f for f in removed_files if self._is_safe_arcname(f)]
        for name in set(removed_files) - set(safe_files):
            self._log(f"  ! skip unsafe path: {name}", RED)
        if not safe_files:
            return

        # 分批删除, 避免命令行过长
        batch_size = 50
        for i in range(0, len(safe_files), batch_size):
            batch = safe_files[i:i + batch_size]
            quoted = " ".join(shlex.quote(f) for f in batch)
            self.ssh(f"cd {shlex.quote(self.remote_dir)} && rm -f -- {quoted}")

        # 清理删除后遗留的空目录 (不会动非空目录)
        self.ssh(
            f"cd {shlex.quote(self.remote_dir)} && "
            "find . -mindepth 1 -type d -empty -delete"
        )
        self._log(f"Remote deleted: {len(safe_files)} file(s)", GREEN)

    @staticmethod
    def _is_safe_arcname(arcname: str) -> bool:
        """防止清单被篡改后误删远程目录之外的文件"""
        return (
            arcname
            and not arcname.startswith("/")
            and ".." not in arcname.split("/")
        )

    # ---------- 内部: 日志 ----------

    def _log(self, msg, color):
        if self.verbose:
            cprint(msg, color)
