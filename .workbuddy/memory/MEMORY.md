# 项目记忆 - 数据分析 Agent

## 项目架构
- LangChain 数据分析 Agent，使用 qwen3-32b 模型（DashScope API）
- 三个工具：DuckDuckGo 搜索、Python 代码执行、MySQL 查询
- FastAPI Web 后端（app.py），SSE 流式接口
- Vue 3 CDN 前端（static/），深色科技风 UI

## 关键文件
- `agent.py`：Agent 核心 + `create_agent_executor()` 工厂函数
- `app.py`：FastAPI 入口
- `static/`：前端文件（index.html, app.js, style.css）
- `tools/search_tools.py`：工具定义

## 启动方式
```bash
./venv/Scripts/python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

## 技术选型偏好
- 前端：Vue 3 CDN 模式（零构建），深色科技风 UI
- 后端：FastAPI + SSE 流式输出
- 用户选择了全部功能特性：中间步骤展示、流式输出、会话历史、Markdown 渲染
