"""
数据分析 Agent Web 后端
FastAPI + SSE 流式接口
"""
import json
import uuid
import logging
import sqlite3
import threading
import sys
import os
from datetime import datetime, timedelta
from typing import Optional
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import HumanMessage

from agent import create_agent_executor
from config import SERVER_CONFIG, DB_CONFIG

logger = logging.getLogger(__name__)

# ============================================================
# 初始化
# ============================================================

app = FastAPI(title="数据分析 Agent", description="基于 LangChain 的数据分析智能助手")

app.add_middleware(
    CORSMiddleware,
    allow_origins=SERVER_CONFIG.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)

agent_executor, tools, llm = create_agent_executor()


# ============================================================
# 数据库后端选择：MySQL > SQLite
# ============================================================

_db_lock = threading.Lock()
_use_mysql = False

# 尝试连接 MySQL
try:
    import pymysql
    _test_conn = pymysql.connect(
        host=DB_CONFIG.host, port=DB_CONFIG.port,
        user=DB_CONFIG.user, password=DB_CONFIG.password,
        database=DB_CONFIG.name, connect_timeout=5,
    )
    _test_conn.close()
    _use_mysql = True
    logger.info("✅ 使用 MySQL 持久化 (%s:%d/%s)", DB_CONFIG.host, DB_CONFIG.port, DB_CONFIG.name)
except Exception as e:
    logger.warning("⚠️  MySQL 不可用 (%s)，回退到 SQLite", e)


def _get_mysql_conn():
    """获取 MySQL 连接"""
    return pymysql.connect(
        host=DB_CONFIG.host, port=DB_CONFIG.port,
        user=DB_CONFIG.user, password=DB_CONFIG.password,
        database=DB_CONFIG.name, charset="utf8mb4",
    )


def _get_sqlite_conn():
    """获取 SQLite 连接 (WAL 模式)"""
    conn = sqlite3.connect(str(Path("sessions.db")), timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """初始化数据库表"""
    if _use_mysql:
        conn = _get_mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS sessions (
                        id VARCHAR(64) PRIMARY KEY,
                        title VARCHAR(255) DEFAULT '新对话',
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        messages JSON DEFAULT NULL,
                        INDEX idx_sessions_updated (updated_at)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
            conn.commit()
        finally:
            conn.close()
    else:
        conn = _get_sqlite_conn()
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT DEFAULT '新对话',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    messages TEXT DEFAULT '[]'
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at)")
            conn.commit()
        finally:
            conn.close()


init_db()


# ============================================================
# 会话 CRUD
# ============================================================

def save_session(session_id: str, title: str, messages: list):
    """保存会话到数据库"""
    now = datetime.now().isoformat()
    messages_json = json.dumps(messages, ensure_ascii=False)

    if _use_mysql:
        conn = _get_mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO sessions (id, title, created_at, updated_at, messages) "
                    "VALUES (%s, %s, %s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE title=VALUES(title), updated_at=VALUES(updated_at), messages=VALUES(messages)",
                    (session_id, title, now, now, messages_json)
                )
            conn.commit()
        finally:
            conn.close()
    else:
        with _db_lock:
            conn = _get_sqlite_conn()
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO sessions (id, title, created_at, updated_at, messages) VALUES (?, ?, ?, ?, ?)",
                    (session_id, title, now, now, messages_json)
                )
                conn.commit()
            finally:
                conn.close()


def load_session(session_id: str) -> Optional[dict]:
    """加载会话"""
    if _use_mysql:
        conn = _get_mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title, created_at, messages FROM sessions WHERE id = %s",
                    (session_id,)
                )
                row = cur.fetchone()
            if row:
                return {"id": row[0], "title": row[1], "created_at": str(row[2]), "messages": json.loads(row[3])}
            return None
        finally:
            conn.close()
    else:
        conn = _get_sqlite_conn()
        try:
            row = conn.execute(
                "SELECT id, title, created_at, messages FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if row:
                return {"id": row[0], "title": row[1], "created_at": row[2], "messages": json.loads(row[3])}
            return None
        finally:
            conn.close()


def list_sessions() -> list:
    """列出所有会话"""
    if _use_mysql:
        conn = _get_mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title, created_at, messages FROM sessions ORDER BY updated_at DESC LIMIT 100"
                )
                rows = cur.fetchall()
            result = []
            for row in rows:
                msgs = json.loads(row[3]) if row[3] else []
                result.append({
                    "id": row[0], "title": row[1], "created_at": str(row[2]), "message_count": len(msgs),
                })
            return result
        finally:
            conn.close()
    else:
        conn = _get_sqlite_conn()
        try:
            rows = conn.execute(
                "SELECT id, title, created_at, messages FROM sessions ORDER BY updated_at DESC LIMIT 100"
            ).fetchall()
            result = []
            for row in rows:
                msgs = json.loads(row[3])
                result.append({
                    "id": row[0], "title": row[1], "created_at": row[2], "message_count": len(msgs),
                })
            return result
        finally:
            conn.close()


def delete_session_db(session_id: str) -> bool:
    """删除会话"""
    if _use_mysql:
        conn = _get_mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM sessions WHERE id = %s", (session_id,))
                affected = cur.rowcount
            conn.commit()
            return affected > 0
        finally:
            conn.close()
    else:
        with _db_lock:
            conn = _get_sqlite_conn()
            try:
                cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
                conn.commit()
                return cursor.rowcount > 0
            finally:
                conn.close()


def cleanup_expired_sessions(days: int = 30):
    """清理过期会话"""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    if _use_mysql:
        conn = _get_mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM sessions WHERE updated_at < %s", (cutoff,))
                affected = cur.rowcount
            conn.commit()
            if affected > 0:
                logger.info("已清理 %d 条过期会话 (> %d 天)", affected, days)
        finally:
            conn.close()
    else:
        with _db_lock:
            conn = _get_sqlite_conn()
            try:
                cursor = conn.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff,))
                conn.commit()
                if cursor.rowcount > 0:
                    logger.info("已清理 %d 条过期会话 (> %d 天)", cursor.rowcount, days)
            finally:
                conn.close()


# 启动时清理过期会话
cleanup_expired_sessions()


# ============================================================
# SSE 事件构造
# ============================================================

def sse_event(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ============================================================
# API 路由
# ============================================================

@app.post("/api/chat")
async def chat(request: Request):
    """核心聊天接口 - SSE 流式响应"""
    body = await request.json()
    user_message = body.get("message", "")
    session_id = body.get("session_id", "")

    # 会话管理
    if not session_id:
        session_id = str(uuid.uuid4())
    session = load_session(session_id)
    if not session:
        session = {
            "id": session_id,
            "title": user_message[:50] if user_message else "新对话",
            "created_at": datetime.now().isoformat(),
            "messages": [],
        }

    # 添加用户消息
    session["messages"].append({
        "role": "user",
        "content": user_message,
        "timestamp": datetime.now().isoformat(),
    })

    # 更新标题
    if session["title"] == "新对话" and user_message:
        session["title"] = user_message[:50]

    # 先保存用户消息
    try:
        save_session(session_id, session["title"], session["messages"])
    except Exception as e:
        logger.error("保存用户消息失败: %s", e)

    # ============================================================
    # SSE 流
    # ============================================================

    async def event_generator():
        final_answer = ""
        tool_calls_log = []

        try:
            yield sse_event("metadata", {"session_id": session_id, "title": session["title"]})
            yield sse_event("thinking_start", {"message": "开始分析..."})

            chat_messages = [HumanMessage(content=user_message)]
            full_response = ""

            async for event in agent_executor.astream_events(
                {"messages": chat_messages},
                version="v2",
            ):
                event_type = event.get("event", "")
                event_name = event.get("name", "unknown")
                event_data = event.get("data", {})

                if event_type == "on_chat_model_stream":
                    chunk = event_data.get("chunk")
                    if chunk and hasattr(chunk, "content") and chunk.content:
                        content = chunk.content
                        if isinstance(content, list):
                            content = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
                        else:
                            content = str(content)
                        if content:
                            full_response += content
                            yield sse_event("token", {"content": content})

                elif event_type == "on_chat_model_start":
                    tool_calls = event_data.get("input", {}).get("messages", [])
                    if tool_calls:
                        last_msg = tool_calls[-1] if tool_calls else {}
                        tool_calls_list = getattr(last_msg, "tool_calls", []) if hasattr(last_msg, "tool_calls") else []
                        for tc in tool_calls_list:
                            if isinstance(tc, dict):
                                func = tc.get("function", {})
                                name = func.get("name", tc.get("name", "unknown"))
                                args = func.get("arguments", tc.get("args", "{}"))
                            else:
                                name = getattr(tc, "name", "unknown")
                                args = str(getattr(tc, "args", {}))
                            yield sse_event("tool_call_decision", {
                                "name": name,
                                "args": str(args)[:500],
                            })

                elif event_type == "on_tool_start":
                    tool_input = str(event_data.get("input", ""))
                    if len(tool_input) > 2000:
                        tool_input = tool_input[:2000] + "...(已截断)"
                    tool_calls_log.append({"name": event_name, "input": tool_input, "output": None, "status": "running"})
                    yield sse_event("tool_start", {"tool_name": event_name, "input": tool_input})

                elif event_type == "on_tool_end":
                    tool_output = str(event_data.get("output", ""))
                    if len(tool_output) > 2000:
                        full_len = len(tool_output)
                        tool_output = tool_output[:2000] + f"\n... (输出已截断, 完整长度: {full_len} 字符)"
                    for tc in tool_calls_log:
                        if tc["name"] == event_name and tc["status"] == "running":
                            tc["output"] = tool_output
                            tc["status"] = "done"
                            yield sse_event("tool_end", {"tool_name": event_name, "output": tool_output})
                            break

                elif event_type == "on_chain_end" and event_name == "LangGraph":
                    output = event_data.get("output", {})
                    messages = output.get("messages", [])
                    for msg in reversed(messages):
                        if hasattr(msg, "content") and msg.content and getattr(msg, "type", "") == "ai":
                            final_output = str(msg.content)
                            break
                    if final_output and not final_answer:
                        yield sse_event("answer", {"content": final_output})
                        final_answer = final_output

        except Exception as e:
            logger.exception("Agent 执行异常")
            yield sse_event("error", {"message": str(e), "detail": type(e).__name__})

        yield sse_event("done", {"message": "执行完毕"})

        # 使用流式累积的响应（如果有的话），否则用最终回答
        answer = full_response or final_answer

        session["messages"].append({
            "role": "assistant",
            "content": answer,
            "timestamp": datetime.now().isoformat(),
            "tool_calls": tool_calls_log,
        })

        try:
            save_session(session_id, session["title"], session["messages"])
        except Exception as e:
            logger.error("保存会话失败: %s", e)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@app.get("/api/sessions")
async def get_sessions():
    """获取所有会话列表"""
    return JSONResponse(list_sessions())


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str):
    """获取指定会话详情（含完整消息）"""
    session = load_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    return JSONResponse(session)


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除指定会话"""
    if not delete_session_db(session_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    return JSONResponse({"message": "会话已删除"})


# ============================================================
# 静态文件服务与根路由
# ============================================================

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/healthz")
async def healthz():
    """健康检查端点"""
    return JSONResponse({
        "status": "ok",
        "storage": "mysql" if _use_mysql else "sqlite",
        "timestamp": datetime.now().isoformat(),
    })


@app.get("/")
async def index():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


# ============================================================
# 启动入口
# ============================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=SERVER_CONFIG.host, port=SERVER_CONFIG.port)
