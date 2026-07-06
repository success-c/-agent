# 架构文档

## 系统架构

```mermaid
flowchart TB
    subgraph Client["浏览器客户端"]
        UI["SPA 前端<br/>index.html + app.js"]
        SSE["EventSource<br/>SSE 接收"]
    end

    subgraph Server["FastAPI 服务端"]
        Router["路由层<br/>GET / | POST /api/chat | /api/sessions"]
        Session["会话管理<br/>SQLite (WAL)"]
        Agent["Agent 引擎<br/>CompiledStateGraph"]
    end

    subgraph LLM["LLM 层"]
        DashScope["阿里云百炼<br/>qwen3-32b<br/>OpenAI 兼容 API"]
    end

    subgraph Tools["工具层"]
        Search["search<br/>DuckDuckGo"]
        PyExec["python_executor<br/>沙箱 Python"]
        SQL["query_database<br/>MySQL 查询"]
    end

    UI -->|"POST /api/chat"| Router
    UI -->|"SSE"| SSE
    Router --> Session
    Router --> Agent
    Agent -->|"tool_calls"| Tools
    Agent -->|"流式 token"| SSE
    Agent <-->|"ChatOpenAI"| DashScope
    Search -->|"HTTP"| DuckDuckGo["DuckDuckGo API"]
    SQL -->|"SQLAlchemy"| MySQL["MySQL 数据库"]
```

## 数据流

一次完整的用户对话流程：

```mermaid
sequenceDiagram
    participant U as 用户
    participant FE as 前端 (app.js)
    participant BE as FastAPI
    participant AG as Agent (CompiledStateGraph)
    participant LLM as DashScope
    participant T as 工具层

    U->>FE: 输入问题
    FE->>BE: POST /api/chat {"message":"...", "session_id":"..."}
    BE->>BE: 加载/创建会话
    BE->>AG: invoke({"messages": [HumanMessage(...)]})
    
    loop Agent 循环
        AG->>LLM: 流式请求 (messages)
        LLM-->>AG: token 流 + tool_calls
        AG-->>BE: on_chat_model_stream (token)
        BE-->>FE: SSE event: token
        
        alt 需要调用工具
            AG->>T: 执行工具
            T-->>AG: 工具结果
            AG-->>BE: on_tool_start / on_tool_end
            BE-->>FE: SSE event: tool status
        end
    end

    AG-->>BE: on_chain_end (LangGraph)
    BE-->>FE: SSE event: done
    BE->>BE: 保存会话到 SQLite
    FE->>U: 渲染完整回答
```

## 模块详解

### `agent.py` — Agent 引擎

- 初始化 `ChatOpenAI` 客户端，指向 DashScope API
- 注册三个工具：`search`、`python_executor`、`query_database`
- 使用 LangChain 1.x `create_agent` 创建 `CompiledStateGraph`
- 导出 `create_agent_executor()` 供 `app.py` 调用

```python
agent = create_agent(model=llm, tools=tools)
# 返回 CompiledStateGraph，替代旧版 AgentExecutor
```

### `app.py` — Web 服务

| 模块 | 说明 |
|---|---|
| SSE 流式接口 | `POST /api/chat`，解析 `CompiledStateGraph.astream_events()`，转换为 SSE 事件 |
| 会话 CRUD | SQLite + WAL 模式 + 线程锁，支持创建/读取/列表/删除 |
| 过期清理 | 启动时自动清理 30 天前的会话 |
| 静态服务 | `/static` 目录挂载，`/` 返回 `index.html` |

**SSE 事件类型：**

| 事件 | 触发时机 | data 内容 |
|---|---|---|
| `metadata` | 连接建立 | `session_id` |
| `thinking_start` | LLM 开始推理 | 提示文字 |
| `token` | 流式输出 | 增量文本 `content` |
| `tool_call_decision` | LLM 决定调用工具 | `name`, `args` |
| `tool_status` | 工具开始/结束 | `name`, `status`, `output` |
| `answer` | 兜底回答 | `content` |
| `error` | 异常 | `message`, `detail` |
| `done` | 本轮结束 | 确认消息 |

### `tools/search_tools.py` — 工具实现

**安全模型：**

```
代码输入 → 行数检查 → 正则黑名单 → 白名单内置函数 → 线程隔离 → 超时控制 → 输出
             ≤200行    禁止危险导入    禁止exec/eval    30秒超时    长度限制
```

- `search` — 封装 DuckDuckGoSearchTool
- `python_executor` — 沙箱执行器，独立的 `threading.Thread` + `redirect_stdout`，`SAFE_BUILTINS` 白名单
- `query_database` — SQLAlchemy QueuePool 连接池（pool_size=5, max_overflow=10, pool_recycle=3600s）

### `config.py` — 配置中心

使用冻结 `dataclass`（`frozen=True`）确保配置不可变：

| 配置类 | 来源 | 字段 |
|---|---|---|
| `LLMConfig` | `DASHSCOPE_API_KEY` | `api_key`, `base_url`, `model`, `temperature`, `timeout` |
| `DatabaseConfig` | `DB_*` | `user`, `password`, `host`, `port`, `name`, `uri` |
| `ServerConfig` | `SERVER_*` / `CORS_ORIGINS` | `host`, `port`, `cors_origins` |
| `SecurityConfig` | 硬编码 | `max_output_length`, `max_code_lines`, `forbidden_imports` |

### `static/` — 前端

- 类 Vue.js 响应式单页应用
- 左侧会话列表 + 右侧聊天区域
- 支持 Markdown 渲染 + highlight.js 代码高亮
- 通过 `EventSource` 接收 SSE 流式输出

## 会话持久化

```
sessions.db (SQLite)
├── PRAGMA journal_mode=WAL    # 并发读写
├── PRAGMA busy_timeout=5000   # 锁等待
└── sessions 表
    ├── id          TEXT PK    # UUID
    ├── title       TEXT       # 首条消息截断
    ├── created_at  TEXT       # ISO 8601
    ├── updated_at  TEXT       # ISO 8601
    └── messages    TEXT       # JSON 数组
```

每条消息结构：

```json
{
  "role": "user" | "assistant",
  "content": "消息内容",
  "timestamp": "2026-07-06T12:00:00",
  "tool_calls": [
    {"name": "search", "input": "...", "output": "...", "status": "done"}
  ]
}
```

## 关键设计决策

| 决策 | 原因 |
|---|---|
| LangChain 1.x `create_agent` | `initialize_agent` 在 1.x 已移除，新 API 基于 LangGraph StateGraph |
| `.env` UTF-8 without BOM | `python-dotenv` 会将 BOM 字符拼入变量名 |
| Python 沙箱用线程而非进程 | 足够安全（白名单 + 超时），且性能更好 |
| SQLite WAL 模式 | 支持并发读写，避免锁冲突 |
| 流式 `astream_events` 而非 `astream` | 需要区分 token/工具/错误等细粒度事件 |
