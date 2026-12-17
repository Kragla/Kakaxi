#!/usr/bin/env python3
import argparse
import base64
import json
import os
import sys
import urllib.request

BASE = os.environ.get("OPENCODE_URL", "http://127.0.0.1:4096")
SID_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".opencode_sid")


def auth_header():
    user = os.environ.get("OPENCODE_SERVER_USERNAME", "opencode")
    pw = os.environ.get("OPENCODE_SERVER_PASSWORD", "")
    if not pw:
        return {}
    token = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode()
    return {"Authorization": f"Basic {token}"}


def api(method, path, body=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", **auth_header()},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read().decode())


def load_sid():
    if os.path.exists(SID_FILE):
        with open(SID_FILE) as f:
            sid = f.read().strip()
            if sid:
                return sid
    return None


def save_sid(sid):
    with open(SID_FILE, "w") as f:
        f.write(sid)


def ensure_session(force_new=False):
    if force_new:
        return api("POST", "/session", {"title": "python-chat"})["id"]
    sid = None
    try:
        sid = api("GET", "/session/current")["id"]
    except Exception:
        pass
    if sid:
        return sid
    sid = load_sid()
    if sid:
        try:
            api("GET", f"/session/{sid}")
            return sid
        except Exception:
            pass
    return api("POST", "/session", {"title": "python-chat"})["id"]


def main():
    parser = argparse.ArgumentParser(description="与 opencode server 聊天")
    parser.add_argument("-n", "--new", action="store_true", help="直接开启新会话")
    parser.add_argument("-f", "--file", metavar="FILE", help="从文件读取内容作为提问,提问后退出")
    parser.add_argument("-v", "--verbose", action="store_true", help="显示思考与工具调用细节")
    args = parser.parse_args()

    if args.file and not os.path.exists(args.file):
        print(f"[错误] 文件不存在: {args.file}")
        sys.exit(1)

    verbose = args.verbose or os.environ.get("VERBOSE", "").lower() in ("1", "true", "yes")
    sid = ensure_session(args.new)
    save_sid(sid)
    print(f"[会话 {sid} 已就绪] 输入 Ctrl+D 或 /quit 退出;/new 开新会话")

    if args.file:
        with open(args.file, encoding="utf-8") as f:
            text = f.read().strip()
        if not text:
            print("[错误] 文件内容为空")
            sys.exit(1)
        reply = api(
            "POST",
            f"/session/{sid}/message",
            {"parts": [{"type": "text", "text": text}]},
        )
        print("AI > ", end="")
        for part in reply.get("parts", []):
            t = part.get("type")
            if t == "reasoning" and verbose:
                print(f"\n[思考] {part.get('text', '')}", end="")
            elif t == "tool" and verbose:
                print(f"\n[工具] {part.get('tool', '')} state={part.get('state', '')}", end="")
            elif t == "text":
                print(part.get("text", ""), end="")
        print()
        return

    while True:
        try:
            text = input("你> ")
        except EOFError:
            print()
            break
        text = text.strip()
        if not text:
            continue
        if text == "/quit":
            break
        if text == "/new":
            sid = api("POST", "/session", {"title": "python-chat"})["id"]
            save_sid(sid)
            print(f"[已开新会话 {sid}]")
            continue
        reply = api(
            "POST",
            f"/session/{sid}/message",
            {"parts": [{"type": "text", "text": text}]},
        )
        print("AI > ", end="")
        for part in reply.get("parts", []):
            t = part.get("type")
            if t == "reasoning" and verbose:
                print(f"\n[思考] {part.get('text', '')}", end="")
            elif t == "tool" and verbose:
                print(f"\n[工具] {part.get('tool', '')} state={part.get('state', '')}", end="")
            elif t == "text":
                print(part.get("text", ""), end="")
        print()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[错误] {e}")
        sys.exit(1)