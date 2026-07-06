# 数据分析 Agent

基于 LangChain + FastAPI 构建的智能数据分析助手，支持自然语言交互、搜索引擎、Python 代码执行和 MySQL 数据库查询。

## 功能特性

- **自然语言交互** — 通过对话式界面与 AI 交互，支持 SSE 流式输出
- **搜索引擎** — 集成 DuckDuckGo，实时获取最新资讯
- **Python 沙箱** — 安全执行 Python 代码，用于数据计算与分析
- **数据库查询** — 连接 MySQL 数据库，用自然语言生成并执行 SQL
- **会话管理** — 多会话支持，SQLite 持久化存储，历史记录可回溯

## 技术栈

| 层级 | 技术 |
|---|---|
| LLM | 阿里云百炼 DashScope (qwen3-32b) |
| Agent 框架 | LangChain 1.3+ (create_agent) |
| Web 后端 | FastAPI + Uvicorn |
| 前端 | HTML/CSS/JS 单页应用 + highlight.js |
| 会话存储 | SQLite (WAL 模式) |
| 数据库 | MySQL (SQLAlchemy 连接池) |

## 快速开始

### 1. 环境要求

- Python 3.11+
- MySQL 8.0+（可选，不配置则数据库工具不加载）

### 2. 安装依赖

```bash
python -m venv venv
.\venv\Scripts\Activate.ps1   # Windows
pip install -r requirements.txt
```

### 3. 配置环境变量

复制 `.envcopy` 为 `.env`，填写配置：

```bash
DASHSCOPE_API_KEY=sk-your-api-key   # 阿里云百炼 API Key（必填）
DB_USER=root                         # MySQL 用户名（可选）
DB_PASSWORD=root                     # MySQL 密码（可选）
DB_HOST=127.0.0.1                    # MySQL 地址（可选）
DB_PORT=3306                         # MySQL 端口（可选）
DB_NAME=blob                         # 数据库名（可选）
SERVER_HOST=0.0.0.0                  # 监听地址
SERVER_PORT=8000                     # 监听端口
```

> 注意：`.env` 文件必须保存为 **UTF-8 without BOM** 编码，否则 `python-dotenv` 无法正确解析第一个变量。

### 4. 启动服务

```bash
python app.py
```

访问 `http://localhost:8000` 即可使用。

### 5. API 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/` | 前端页面 |
| `GET` | `/healthz` | 健康检查 |
| `POST` | `/api/chat` | 发送消息（SSE 流式） |
| `GET` | `/api/sessions` | 获取会话列表 |
| `GET` | `/api/sessions/{id}` | 获取会话详情 |
| `DELETE` | `/api/sessions/{id}` | 删除会话 |

## 项目结构

```
.
├── agent.py              # Agent 核心：LLM 初始化 + 工具注册
├── app.py                # FastAPI 后端：SSE 流式接口 + 会话管理
├── config.py             # 集中配置：LLM / 数据库 / 服务器参数
├── requirements.txt      # Python 依赖
├── .env                  # 环境变量（不入库）
├── .envcopy              # 环境变量模板
├── tools/
│   ├── __init__.py
│   └── search_tools.py   # 工具实现：搜索 / Python 沙箱 / SQL 查询
└── static/
    ├── index.html         # 前端页面
    ├── app.js             # 前端逻辑
    ├── style.css          # 样式
    └── libs/              # 第三方前端库
```

## 工具说明

### search
DuckDuckGo 搜索引擎，用于获取实时信息和最新资讯。

### python_executor
沙箱化 Python 执行器：
- 限制执行时间 30 秒
- 禁止危险模块（`os`, `sys`, `subprocess` 等）
- 白名单内置函数
- 输出长度限制

### query_database
MySQL 查询工具，使用 SQLAlchemy 连接池（pool_size=5, max_overflow=10），仅在配置数据库密码后加载。
