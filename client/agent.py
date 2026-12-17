#!/usr/bin/env python3
# Harness: the loop -- the model's first connection to the real world.
"""
s01_agent_loop.py - The Agent Loop

The entire secret of an AI coding agent in one pattern:

    while stop_reason == "tool_use":
        response = LLM(messages, tools)
        execute tools
        append results

    +----------+      +-------+      +---------+
    |   User   | ---> |  LLM  | ---> |  Tool   |
    |  prompt  |      |       |      | execute |
    +----------+      +---+---+      +----+----+
                          ^               |
                          |   tool_result |
                          +---------------+
                          (loop continues)

This is the core loop: feed tool results back to the model
until the model decides to stop. Production agents layer
policy, hooks, and lifecycle controls on top.
"""

import asyncio
import os
from pathlib import Path
import re
import time
import yaml
import subprocess
import logging

# pip install anthropic
from anthropic import Anthropic
from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client # 服务是SSE换sse_client
from mcp.client.sse import sse_client
from mcp.shared._httpx_utils import create_mcp_http_client

_ENV_FILE = Path(__file__).resolve().parent / ".env"
print(f"Loading .env from: {_ENV_FILE} (exists={_ENV_FILE.exists()})")
# 加载 .env 文件到环境变量(通常在程序入口处执行一次); override=True: 强制用 .env 覆盖系统环境变量
load_dotenv(_ENV_FILE, override=True)

logger = logging.getLogger(__name__)
WORKDIR = Path.cwd()
SKILLS_DIR = WORKDIR / "client/skills"
print(f"Working directory: {WORKDIR}")
print(f"Skills directory: {SKILLS_DIR}")
# ANTHROPIC_BASE_URL:   目前是 https://api.kimi.com/coding/, 必须包月, 暂不可用; 也可以改成https://www.packyapi.com
# LLM_BASE_URL:         目前是 https://api.moonshot.cn/v1, 按量(按Token消耗从充值的余额中扣取费用, 不会过期), 但是不支持ANTHROPIC协议
BASE_URL = os.getenv("ANTHROPIC_BASE_URL")
AUTH_TOKEN = os.environ["ANTHROPIC_AUTH_TOKEN"]
MODEL = os.getenv("MODEL")

class TodoManager:
    VALID_STATUS = ("pending", "in_process", "done")

    def __init__(self):
        self.items = []


    def update(self, items: list) -> str:
        if len(items) > 20:
            raise ValueError("最多只能同时执行20个任务")
        validated, in_process_count = [], 0
        for i, item in enumerate(items):
            text = str(item.get("text", "")).strip()
            status = str(item.get("status", "pending")).lower()
            item_id = str(item.get("id", str(i + 1)))
            if not text:
                raise ValueError(f"任务 {item_id} 的 text 不能为空")
            if status not in self.VALID_STATUS:
                raise ValueError(f"任务 {item_id} 的 status 必须是 'pending', 'in_process' 或 'done'")
            if status == "in_process":
                in_process_count += 1
            validated.append({"id": item_id, "text": text, "status": status})
        
        if in_process_count > 1:
            raise ValueError("同一时间只能执行一个任务")
        self.items = validated
        return self.render()


    def render(self) -> str:
        if not self.items:
            return "当前没有任务"
        lines = []
        for item in self.items:
            maker = "✅" if item["status"] == "done" else ("⏳" if item["status"] == "in_process" else "📝")
            lines.append(f"{maker} [{item['id']}] {item['text']}")
        done = sum(1 for t in self.items if t["status"] == "done")
        lines.append(f"\n总任务数: {len(self.items)}, 已完成: {done}, 待处理: {len(self.items) - done}")
        return "\n".join(lines)
    

class SkillLoader:
    def __init__(self, skills_dir: Path):
        self.skills_dir = skills_dir
        self.skills = {}
        self._load_all()

    def _load_all(self):
        if not self.skills_dir.exists():
            return
        for f in sorted(self.skills_dir.rglob("SKILL.md")):
            text = f.read_text(encoding="utf-8")
            meta, body = self._parse_frontmatter(text)
            name = meta.get("name", f.parent.name)
            self.skills[name] = {"meta": meta, "body": body, "path": str(f)}

    def _parse_frontmatter(self, text: str) -> tuple:
        """Parse YAML frontmatter between --- delimiters."""
        match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
        if not match:
            return {}, text
        try:
            meta = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            meta = {}
        return meta, match.group(2).strip()

    def get_descriptions(self) -> str:
        """Layer 1: short descriptions for the system prompt."""
        if not self.skills:
            return "(no skills available)"
        lines = []
        for name, skill in self.skills.items():
            desc = skill["meta"].get("description", "No description")
            tags = skill["meta"].get("tags", "")
            line = f"  - {name}: {desc}"
            if tags:
                line += f" [{tags}]"
            lines.append(line)
        return "\n".join(lines)

    def get_content(self, name: str) -> str:
        """Layer 2: full skill body returned in tool_result."""
        skill = self.skills.get(name)
        if not skill:
            return f"Error: Unknown skill '{name}'. Available: {', '.join(self.skills.keys())}"
        return f"<skill name=\"{name}\">\n{skill['body']}\n</skill>"


client = Anthropic(base_url=BASE_URL, auth_token=AUTH_TOKEN)

TODO = TodoManager()
SKILL_LOADER = SkillLoader(SKILLS_DIR)

# MCP
MCP_TOKEN = os.getenv("MCP_TOKEN")
MCP_ENDPOINTS = [u.strip() for u in os.getenv("MCP_ENDPOINTS", "").split(",") if u.strip()]
MCP_TRANSPORT = os.getenv("MCP_TRANSPORT", "streamable").lower()  # streamable | sse

# 工具名 -> 该工具所在的 MCP URL
MCP_TOOL_URLS: dict[str, str] = {}
# 转成 Anthropic tools 列表（启动时填充）
MCP_ANTHROPIC_TOOLS: list[dict] = []
def _mcp_headers() -> dict:
    if not MCP_TOKEN:
        return {}
    return {"Authorization": f"Bearer {MCP_TOKEN}"}
def _tool_to_anthropic(tool) -> dict:
    schema = tool.inputSchema
    if not isinstance(schema, dict):
        schema = {"type": "object", "properties": {}}
    return {
        "name": tool.name,
        "description": (tool.description or tool.name)[:800],
        "input_schema": schema,
    }
async def _list_tools_from_url(url: str) -> list:
    headers = _mcp_headers()
    if MCP_TRANSPORT == "sse":
        async with sse_client(url, headers=headers) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                return list(listed.tools)
    # 推荐：新 streamable API
    async with create_mcp_http_client(headers=headers) as http_client:
        async with streamable_http_client(url, http_client=http_client) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                return list(listed.tools)
def load_mcp_tools(local_tool_names: set[str]) -> list[dict]:
    """启动时调用：拉取各 MCP 工具，写入 MCP_TOOL_URLS / MCP_ANTHROPIC_TOOLS。"""
    MCP_TOOL_URLS.clear()
    MCP_ANTHROPIC_TOOLS.clear()
    out: list[dict] = []
    if not MCP_ENDPOINTS:
        print("[mcp] MCP_ENDPOINTS 为空，跳过 MCP")
        return out
    for url in MCP_ENDPOINTS:
        print(f"[mcp] 连接: {url} (transport={MCP_TRANSPORT})")
        try:
            tools = asyncio.run(_list_tools_from_url(url))
        except Exception as e:
            print(f"[mcp] 连接失败 {url}: {e}")
            continue
        for t in tools:
            if t.name in local_tool_names or t.name in MCP_TOOL_URLS:
                print(f"[mcp] 跳过重名: {t.name}")
                continue
            MCP_TOOL_URLS[t.name] = url
            item = _tool_to_anthropic(t)
            MCP_ANTHROPIC_TOOLS.append(item)
            out.append(item)
            print(f"[mcp] + {t.name}")
    print(f"[mcp] 共加载 {len(out)} 个工具")
    return out
async def _call_mcp_tool_async(name: str, arguments: dict) -> str:
    url = MCP_TOOL_URLS[name]
    headers = _mcp_headers()
    if MCP_TRANSPORT == "sse":
        async with sse_client(url, headers=headers) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments=arguments or {})
                parts = [
                    getattr(c, "text", None) or str(c) for c in result.content
                ]
                text = "\n".join(parts).strip()
                return text[:50000] if text else "(empty mcp result)"
    async with create_mcp_http_client(headers=headers) as http_client:
        async with streamable_http_client(url, http_client=http_client) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments=arguments or {})
                parts = [
                    getattr(c, "text", None) or str(c) for c in result.content
                ]
                text = "\n".join(parts).strip()
                return text[:50000] if text else "(empty mcp result)"
def call_mcp_tool(name: str, arguments: dict) -> str:
    if name not in MCP_TOOL_URLS:
        return f"Unknown MCP tool: {name}"
    last_err = None
    for attempt in range(2):
        try:
            return asyncio.run(_call_mcp_tool_async(name, arguments))
        except Exception as e:
            last_err = e
            # 每次调用都是新建会话, 偶发的网关异常(如 Unexpected content type / session 失效)重试一次即可
            print(f"[mcp] {name} 调用失败({type(e).__name__}: {e})" + (", 重试中..." if attempt == 0 else ""))
    return f"Error calling MCP tool {name}: {last_err}"


# SYSTEM = f"You are a coding agent at {os.getcwd()}. Use bash to solve tasks. Act, don't explain."
SYSTEM = f"""You are a coding agent at {WORKDIR}.
Act, don't just explain. Prefer tools to investigate and fix problems in the workspace.
When a task matches specialized knowledge below, call load_skill first, then follow that skill. For ordinary coding/shell work, use bash and file tools directly—do not wait for a skill.
Skills available:
{SKILL_LOADER.get_descriptions()}
MCP tools (app_*/form_*/business_* etc.) are available when listed by the server; for write operations ask the user before calling."""
SUBAGENT_SYSTEM = f"You are a coding subagent at {WORKDIR}. Complete the given task, then summarize your findings."

CHILD_TOOLS = [
    {
        "name": "bash",
        "description": "Run a shell command.",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"}
            },
            "required": ["command"]
        }
    },
    {
        "name": "read_file",
        "description": "Read file contents.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "limit": {"type": "integer"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "write_file", "description": "Write content to file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"}}, "required": ["path", "content"]
        }
    },
    {
        "name": "edit_file", "description": "Replace exact text in file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"}},
                "required": ["path", "old_text", "new_text"]
            }
        },
    {
        "name": "todo", "description": "Update task list. Track progress on multi-step tasks.",
        "input_schema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "text": {"type": "string"},
                            "status": {"type": "string", "enum": ["pending", "in_process", "done"]}
                        },
                        "required": ["id", "text", "status"]
                    }
                }
            },
            "required": ["items"]
        }
    },
    {
        "name": "load_skill", "description": "Load a skill by name.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Skill name to load"}
            },
            "required": ["name"]
        }
    }
]
TASK_TOOL = {
    "name": "task",
    "description": "Spawn a subagent with fresh context. It shares the filesystem but not conversation history.",
    "input_schema": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string"},
            "description": {
                "type": "string",
                "description": "Short description of the task",
            },
        },
        "required": ["prompt"],
    },
}
# 本地工具名，用于和 MCP 去重
_LOCAL_NAMES = {t["name"] for t in CHILD_TOOLS} | {"task"}
load_mcp_tools(_LOCAL_NAMES)
PARENT_TOOLS = CHILD_TOOLS + [TASK_TOOL] + MCP_ANTHROPIC_TOOLS

TOOL_HANDLERS = {
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: read_file(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: write_file(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: edit_file(kw["path"], kw["old_text"], kw["new_text"]),
    "todo":       lambda **kw: TODO.update(kw["items"]),
    "load_skill": lambda **kw: SKILL_LOADER.get_content(kw["name"]),
}

def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"Path escapes workspace: {p}")
    return path


def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"
    try:
        r = subprocess.run(['bash', '-c', command], shell=True, cwd=os.getcwd(), capture_output=True, text=True, timeout=120, encoding='utf-8', errors='replace')
        out = (r.stdout + r.stderr).strip()
        return out[:50000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"


def write_file(path: str, content: str) -> str:
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        # with open(path, "w", encoding="utf-8") as f:
        #     f.write(content)
        # return f"File written: {path}"
        fp.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} bytes({path})"
    except Exception as e:
        return f"Error writing file {path}: {e}"


def read_file(path: str, limit: int = None) -> str:
    try:
        lines = safe_path(path).read_text(encoding="utf-8").splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... ({len(lines) - limit} more)"]
        return "\n".join(lines)[:50000]
    except Exception as e:
        return f"Error: {e}"
    

def edit_file(path: str, old_text: str, new_text: str) -> str:
    try:
        fp = safe_path(path)
        content = fp.read_text(encoding="utf-8")
        if old_text not in content:
            return f"Error: Text not found in {path}"
        fp.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
        return f"Edited {path}"
    except Exception as e:
        return f"Error: {e}"
    

def llm_call(messages: list, system: str, tools: list, max_tokens: int = 8000, max_retries: int = 4):
    """LLM 请求 + 重试: 网关偶发 4xx/5xx/超时时不让整个 Agent 直接挂掉。"""
    last_err = None
    for attempt in range(max_retries):
        try:
            return client.messages.create(model=MODEL, system=system, messages=messages, tools=tools, max_tokens=max_tokens)
        except Exception as e:
            last_err = e
            if attempt == max_retries - 1:
                break
            wait = 2 * (attempt + 1)
            print(f"[llm] 请求失败({type(e).__name__}: {e}), {wait}s 后重试 ({attempt + 1}/{max_retries - 1})")
            time.sleep(wait)
    raise last_err


def run_subagent(prompt: str) -> str:
    sub_messages = [{"role": "user", "content": prompt}]
    for _ in range(30): # 最多30轮
        response = llm_call(sub_messages, SUBAGENT_SYSTEM, CHILD_TOOLS)
        sub_messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            break
        results = []
        for block in response.content:
            if block.type == "tool_use":
                handler = TOOL_HANDLERS.get(block.name)
                output = handler(**block.input) if handler else f"Unknown tool: {block.name}"
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)[:50000]})
        sub_messages.append({"role": "user", "content": results})
    return "".join(block.text for block in sub_messages[-1]["content"] if hasattr(block, "text"))


# -- The core pattern: a while loop that calls tools until the model stops --
def agent_loop(messages: list):
    rounds_since_todo = 0
    while True:
        response = llm_call(messages, SYSTEM, PARENT_TOOLS)
        # Append assistant turn
        messages.append({"role": "assistant", "content": response.content})
        # 如果模型的结束原因不是 "tool_use", 就结束循环; 反之, 就是要使用工具, 模型将使用工具获取信息, 然后继续分析问题, 直到模型不再需要使用工具为止(一旦不使用工具那么说明模型已经给出最终答案)
        if response.stop_reason != "tool_use":
            return
        # 执行工具调用的所有结果存储在这里
        results = []
        # 模型回答的内容是一个列表, 每个元素的type标记了该回答内容的类型, type值可能表示模型需要使用一个工具(type="tool_use")或仅代表模型的思考内容(type="thinking")
        used_todo = False
        for block in response.content:
            if block.type == "tool_use":
                output = None
                if block.name == "task":
                    desc = block.input.get("description", "")
                    prompt = block.input.get("prompt", "")
                    print(f"> task: {desc}")
                    output = run_subagent(prompt)
                else:
                    try:
                        #output = handler(**block.input) if handler else f"Unknown tool: {block.name}"
                        if block.name in TOOL_HANDLERS:
                            output = TOOL_HANDLERS[block.name](**dict(block.input))
                        elif block.name in MCP_TOOL_URLS:
                            output = call_mcp_tool(block.name, dict(block.input))
                        else:
                            output = f"Unknown tool: {block.name}"
                    except Exception as e:
                        output = f"Error: {e}"
                    print(f"> {block.name}:")
                    if block.name == "todo":
                        used_todo = True
                print(f"  {str(output)[:200]}")
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        rounds_since_todo = 0 if used_todo else rounds_since_todo + 1
        # 通常results有内容, 但是防止LLM出错或其他原因导致空列表时程序炸掉
        if rounds_since_todo >= 3 and results:
            # results.append({"type": "text", "text": "<reminder>Update your todos.</reminder>"})
            results[-1]["content"] += "\n\n<reminder>Update your todos.</reminder>"
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    history = []
    while True:
        try:
            query = input("\033[36mYOU >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            break
        history.append({"role": "user", "content": query})
        try:
            agent_loop(history)
        except Exception as e:
            # 出错时不让 REPL 直接退出; 并保证 history 对 API 仍然合法
            print(f"\033[31m[agent] 异常: {type(e).__name__}: {e}\033[0m")
            if history and history[-1]["role"] == "assistant" and isinstance(history[-1]["content"], list):
                dangling = [b for b in history[-1]["content"] if getattr(b, "type", None) == "tool_use"]
                if dangling:
                    # assistant 发出了 tool_use 但还没回填结果就炸了, 补一个错误结果, 否则下一轮请求会被 API 拒绝
                    history.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": b.id, "content": f"Error: agent interrupted ({type(e).__name__})"}
                        for b in dangling
                    ]})
            continue
        response_content = history[-1]["content"]
        if isinstance(response_content, list):
            for block in response_content:
                if hasattr(block, "text"):
                    print(block.text)
        print()

