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

import os
import subprocess
import logging

# pip install anthropic
from anthropic import Anthropic
from dotenv import load_dotenv

# 加载 .env 文件到环境变量(通常在程序入口处执行一次); override=True: 强制用 .env 覆盖系统环境变量
load_dotenv(override=True)

logger = logging.getLogger(__name__)
# ANTHROPIC_BASE_URL:   目前是 https://api.kimi.com/coding/, 必须包月, 暂不可用; 也可以改成https://www.packyapi.com
# LLM_BASE_URL:         目前是 https://api.moonshot.cn/v1, 按量(按Token消耗从充值的余额中扣取费用, 不会过期), 但是不支持ANTHROPIC协议
BASE_URL = os.getenv("ANTHROPIC_BASE_URL")
AUTH_TOKEN = os.environ["ANTHROPIC_AUTH_TOKEN"]
MODEL = "deepseek-v4-pro"

client = Anthropic(base_url=BASE_URL, auth_token=AUTH_TOKEN)

SYSTEM = f"You are a coding agent at {os.getcwd()}. Use bash to solve tasks. Act, don't explain."

TOOLS = [{
    "name": "bash",
    "description": "Run a shell command.",
    "input_schema": {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    },
}, {
    "name": "write_file",
    "description": "Write content to a file. When writing to a file, do not use bash commands to write the file, use this tool instead.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"}
        },
        "required": ["path", "content"],
    },
}]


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
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"File written: {path}"
    except Exception as e:
        return f"Error writing file {path}: {e}"


# -- The core pattern: a while loop that calls tools until the model stops --
def agent_loop(messages: list):
    while True:
        response = client.messages.create(model=MODEL, system=SYSTEM, messages=messages, tools=TOOLS, max_tokens=8000,)
        # Append assistant turn
        messages.append({"role": "assistant", "content": response.content})
        # 如果模型的结束原因不是 "tool_use", 就结束循环; 反之, 就是要使用工具, 模型将使用工具获取信息, 然后继续分析问题, 直到模型不再需要使用工具为止(一旦不使用工具那么说明模型已经给出最终答案)
        if response.stop_reason != "tool_use":
            return
        # 执行工具调用的所有结果存储在这里
        results = []
        # 模型回答的内容是一个列表, 每个元素的type标记了该回答内容的类型, type值可能表示模型需要使用一个工具(type="tool_use")或仅代表模型的思考内容(type="thinking")
        for block in response.content:
            if block.type == "tool_use":
                if block.name == "bash":
                    print(f"\033[33m$ {block.input['command']}\033[0m")
                    output = run_bash(block.input["command"])
                    print(output[:200])
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})
                elif block.name == "write_file":
                    print(f"\033[33m$ write_file {block.input['path']}\033[0m")
                    output = write_file(block.input["path"], block.input["content"])
                    print(output)
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})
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
        agent_loop(history)
        response_content = history[-1]["content"]
        if isinstance(response_content, list):
            for block in response_content:
                if hasattr(block, "text"):
                    print(block.text)
        print()