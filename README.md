# Kakaxi

## 快速选择历史文本粘贴到用户当前操作界面
- 代码编辑器: 选择保存好的代码片段粘贴到当前位置
- ssh客户端: 选择保存好的ssh脚本命令粘贴到命令行编辑区内
- Navicat中需要执行常用的SQL脚本的时候: 选择保存好的常用SQL脚本粘贴到当前位置

## 项目整体结论

该项目 (`D:\others.projects\tools`) 是一个**面向 Windows 开发者的多功能工具箱**（"瑞士军刀"），聚焦于：

- **开发效率提升**（代码片段粘贴、一键发布部署）
- **远程运维**（远程桌面、端口转发、SSH管理）
- **网络测试与 AI 编程代理实验**

---

## 详细文件分析

### 🔥 核心工具

| 文件 | 功能 |
|------|------|
| **`kakaxi.py`** (27KB) | **文本片段快速粘贴工具** — 通过全局热键唤起 Tkinter 窗口，搜索并粘贴预设的代码片段/SSH命令/SQL脚本到当前应用。依赖: `pyautogui`、`keyboard`、`OpenCV`、`ctypes`(Windows API)。核心类 `Kakaxi`，支持热键注册、窗体闪烁切换、输入搜索过滤、回车执行粘贴。命令模板路径配置在 `resources/CommandSettings`。 |
| **`publish.py`** (11KB) | **项目一键发布部署** — 自动化 .NET 项目构建（`dotnet publish`）、打包（7z）、上传到远程服务器（TCP直传或SSH/SFTP）、执行远程命令。支持多服务器、多项目配置。核心流程: before_cmds → upload(zip/dir) → remote_cmds → after_cmds。模板变量 `{{path}}`, `{{appalias}}`, `{{version name}}` 等。 |
| **`port_forward.py`** | **SSH 端口转发** — 通过跳板机(堡垒机)建立 SSH 隧道，将本地端口转发到内网目标服务器，基于 `sshtunnel` 库。配置在 `settings.py` 的 `PORT_FORWARD`。 |

### 🖥️ 远程桌面

| 文件 | 功能 |
|------|------|
| **`client/rdt_server.py`** | **远程桌面服务端** — 捕获屏幕截图(PIL ImageGrab)，计算差异帧(NDArray减法)，通过 TCP 发送(端口8578)；接收6字节鼠标/键盘事件并模拟操作(pyautogui/mouse)。帧率约 20fps。 |
| **`client/rdt_client.py`** | **远程桌面客户端** — Tkinter GUI，接收并显示远程桌面画面(OpenCV解码+ImageTk渲染)，将本地的鼠标(左/右/移动/滚轮)/键盘事件打包为6字节结构`>BBHH`发送给服务端，支持缩放(10%-100%)。支持 Windows/macOS/Linux 三平台。 |
| **`client/rdt_keyboard.py`** | **键盘码映射表** — Windows(`keycodeMappingWin`)、Linux(`keycodeMappingX11`)、macOS(`keycodeMappingOsx`) 三平台键盘扫描码到按键名称的完整映射字典。 |

### 🤖 AI / 自动化

| 文件 | 功能 |
|------|------|
| **`client/agent.py`** | **AI 编程代理** — 基于 Anthropic 协议的 AI Agent 循环（tool_use loop），支持调用 `bash` 和 `write_file` 两个工具。System prompt: "You are a coding agent at {cwd}. Use bash to solve tasks. Act, don't explain." 可接入 Kimi/Moonshot 等 API。环境变量: `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`。模型: `deepseek-v4-pro`。 |
| **`client/autoweb.py`** | **Web 自动化** — 基于 Playwright 的浏览器自动化(Edge channel)，自动登录后台系统、遍历分页表格(`el-table`)、处理"处理中"状态的任务记录(删除任务→激活步骤→重新激活)。支持行过滤(`include_txt`/`except_txt`)。 |

### 🌐 网络 / 通信

| 文件 | 功能 |
|------|------|
| **`client/ssh_conn.py`** | **SSH 连接封装(SSHConnection类)** — 基于 Paramiko，支持私钥(RSA/Ed25519)和密码认证。提供 `exec(cmd) → (stdout, stderr)`、`upload(local, remote)`、`download(local, remote)` 方法。延迟创建连接。 |
| **`client/file_utils.py`** | **文件工具** — `Uploader` 类: TCP文件/目录上传器(带进度条`show_processing_bar`)。`find_files()`: 文件递归搜索(支持 include/exclude 过滤)。`copy_dir()`: 多进程(multiprocessing.Pool)目录复制。缓冲区 8192 字节。协议: `1;;;;{size};;;;{relative_path};;;;{remote_dir}`。 |
| **`NetAssist.py`** | **简易 TCP 客户端** — 网络调试助手，连接 TCP 服务端(默认127.0.0.1:8990)并发送消息，输入 exit 退出。 |
| **`client/ddos_t1.py`** | **UDP 洪水测试** — 100线程发送随机1490字节UDP包。需输入目标IP/端口/速度。 |
| **`client/ddos_t2_syn.py`** | **SYN 洪水测试** — 基于 Scapy，10线程发送 TCP SYN 包。目标 `112.17.156.233:5000`。 |

### 🗄️ 数据库

| 文件 | 功能 |
|------|------|
| **`client/db_helper.py`** | **Oracle 数据库助手(DbHelper类)** — 基于 `oracledb`，连接池管理(min=2, max=100)。方法: `execute_query()` 返回所有结果、`execute_query_with_handler()` 逐行回调处理、`execute_non_query()` 执行DML并返回影响行数。使用 `instantclient_11_2`。 |

### 🛠️ 辅助工具

| 文件 | 功能 |
|------|------|
| **`updatefile.py`** | **文件内容更新** — `append_quoted_content(file, content)`: 通过正则 `(\s+"(\[[^"]*)",)` 在文件中匹配并追加引用内容。CLI: `--quoted <file> <content>`。 |
| **`client/settings.py`** | **全局配置** — `PROJECTS`(项目发布配置)、`UPLOAD`(发布流程)、`PRIVATEKEY`(SSH私钥路径)、`KAKAXISETTINGS`(命令模板路径)、`PORT_FORWARD`(端口转发规则)。支持外部 `tools_settings.json` 覆盖配置。 |
| **`TkinterComponents/Select.py`** | **自定义 Tkinter 组件(InputSelect类)** — 复合控件: Entry(输入搜索) + Listbox(下拉选项) + Text(内容预览区，深色背景黄字)。支持动态过滤、选中回调。 |
| **`GradientDescentDemo.py`** | **机器学习教学示例** — 梯度下降法线性回归可视化: 损失函数等高线图 + 参数更新轨迹。数据10个点，迭代100000次，学习率0.0000001，目标最优解(-188.4, 2.67)。 |
| **`client/autoweb_temp.py`** | 存在但未读取，推测为 autoweb.py 的模板/变体。 |

### 📁 资源文件

| 路径 | 说明 |
|------|------|
| `resources/CommandSettings/` | Kakaxi 命令模板目录 |
| `resources/02A2D93E-...png` | 图标资源 |
| `resources/kakaxi.png` | Kakaxi 图标(用于窗体图标识别) |
| `zips/` | 打包输出目录 |
| `screenshot.png` (475KB) | 截图文件 |
| `log.txt` | 日志文件 |
| `Based` | 空标记文件(内容: 可能是标记基线的) |

---

## 技术栈总结

- **语言**: Python 3.10
- **GUI**: Tkinter
- **自动化**: PyAutoGUI, keyboard, mouse, OpenCV, Playwright
- **网络**: socket(TCP/UDP), paramiko(SSH), sshtunnel, scapy
- **AI**: anthropic SDK
- **数据库**: oracledb (Oracle)
- **图像**: PIL/Pillow, OpenCV, numpy
- **打包**: 7z 命令行
- **平台**: 主要 Windows，部分兼容 Linux/macOS

---