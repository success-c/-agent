"""
数据分析 Agent Web 后端
FastAPI + SSE 流式接口
"""

import json
import uuid
import asyncio
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from agent import create_agent_executor

# ============================================================
# 初始化
# ============================================================

app = FastAPI(title="数据分析 Agent", description="基于 LangChain 的数据分析智能助手")

# CORS 配置（开发环境允许所有来源）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 复用 agent.py 中已配置的 agent_executor
agent_executor, tools, llm = create_agent_executor()

# 内存会话存储
sessions: dict[str, dict] = {}


# ============================================================
# SSE 事件构造
# ============================================================

def sse_event(event_type: str, data: dict) -> str:
    """构造标准 SSE 格式事件"""
    return f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ============================================================
# API 端点
# ============================================================

@app.post("/api/chat")
async def chat(request: Request):
    """发送消息，SSE 流式返回 Agent 回答"""
    body = await request.json()
    message = body.get("message", "")
    session_id = body.get("session_id", "")

    if not message:
        return JSONResponse({"error": "message 字段不能为空"}, status_code=400)

    # 如果没有 session_id，创建新会话
    if not session_id:
        session_id = str(uuid.uuid4())
        sessions[session_id] = {
            "id": session_id,
            "created_at": datetime.now().isoformat(),
            "messages": []
        }

    # 确保会话存在
    if session_id not in sessions:
        sessions[session_id] = {
            "id": session_id,
            "created_at": datetime.now().isoformat(),
            "messages": []
        }

    # 添加用户消息到会话历史
    sessions[session_id]["messages"].append({
        "role": "user",
        "content": message,
        "timestamp": datetime.now().isoformat()
    })

    async def event_generator():
        # 1. 发送会话元信息
        yield sse_event("metadata", {"session_id": session_id})

        final_answer = ""
        tool_calls_log = []

        try:
            # 2. 使用 astream_events 捕获 Agent 执行过程
            async for event in agent_executor.astream_events(
                {"input": message},
                version="v2"
            ):
                event_type = event["event"]
                event_name = event.get("name", "")
                event_data = event.get("data", {})

                # --- LLM 开始推理 ---
                if event_type == "on_chat_model_start":
                    yield sse_event("thinking_start", {
                        "message": "正在分析问题..."
                    })

                # --- LLM 流式输出 token ---
                elif event_type == "on_chat_model_stream":
                    chunk = event_data.get("chunk", {})
                    content = getattr(chunk, "content", "")

                    # 检查是否有 tool_calls（LLM 决定调用工具）
                    tool_calls = getattr(chunk, "tool_calls", None)
                    additional_kwargs = getattr(chunk, "additional_kwargs", {})
                    has_tool_calls = bool(tool_calls) or bool(additional_kwargs.get("tool_calls", []))

                    if content and isinstance(content, str) and not has_tool_calls:
                        # 普通文本 token -> 推送给前端
                        yield sse_event("token", {"content": content})
                        final_answer += content
                    elif has_tool_calls:
                        # 工具调用决策
                        tc_list = tool_calls or additional_kwargs.get("tool_calls", [])
                        for tc in tc_list:
                            if isinstance(tc, dict):
                                func = tc.get("function", {})
                                name = func.get("name", tc.get("name", "unknown"))
                                args = func.get("arguments", tc.get("args", "{}"))
                            else:
                                name = getattr(tc, "name", "unknown")
                                args = str(getattr(tc, "args", {}))
                            yield sse_event("tool_call_decision", {
                                "name": name,
                                "args": str(args)[:500]
                            })

                # --- 工具开始执行 ---
                elif event_type == "on_tool_start":
                    tool_input = str(event_data.get("input", ""))
                    if len(tool_input) > 2000:
                        tool_input = tool_input[:2000] + "...(已截断)"
                    # yield sse_event("tool_start", {
                    #     "tool_name": event_name,
                    #     "input": tool_input
                    # })
                    tool_calls_log.append({
                        "name": event_name,
                        "input": tool_input,
                        "output": None,
                        "status": "running"
                    })

                # --- 工具执行结束 ---
                elif event_type == "on_tool_end":
                    tool_output = str(event_data.get("output", ""))
                    if len(tool_output) > 2000:
                        tool_output = tool_output[:2000] + f"\n... (输出已截断，完整长度：{len(str(event_data.get('output', '')))} 字符)"
                    # yield sse_event("tool_end", {
                    #     "tool_name": event_name,
                    #     "output": tool_output
                    # })
                    # 更新工具调用日志
                    for tc in tool_calls_log:
                        if tc["name"] == event_name and tc["status"] == "running":
                            tc["output"] = tool_output
                            tc["status"] = "done"
                            break

                # --- Agent 链结束 ---
                elif event_type == "on_chain_end" and event_name == "AgentExecutor":
                    output = event_data.get("output", {})
                    if isinstance(output, dict):
                        final_output = output.get("output", "")
                    else:
                        final_output = str(output)
                    if final_output and not final_answer:
                        yield sse_event("answer", {"content": final_output})
                        final_answer = final_output

        except Exception as e:
            yield sse_event("error", {
                "message": str(e),
                "detail": type(e).__name__
            })

        # 3. 完成信号
        yield sse_event("done", {"message": "执行完毕"})

        # 4. 保存助手消息到会话历史
        sessions[session_id]["messages"].append({
            "role": "assistant",
            "content": final_answer,
            "timestamp": datetime.now().isoformat(),
            "tool_calls": tool_calls_log
        })

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@app.get("/api/sessions")
async def get_sessions():
    """获取所有会话列表"""
    session_list = []
    for sid, session in sessions.items():
        first_msg = ""
        for msg in session["messages"]:
            if msg["role"] == "user":
                first_msg = msg["content"][:50]
                break
        session_list.append({
            "id": sid,
            "title": first_msg or "新对话",
            "created_at": session["created_at"],
            "message_count": len(session["messages"])
        })
    # 按创建时间倒序排列
    session_list.sort(key=lambda x: x["created_at"], reverse=True)
    return JSONResponse(session_list)


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str):
    """获取指定会话详情"""
    if session_id not in sessions:
        return JSONResponse({"error": "会话不存在"}, status_code=404)
    return JSONResponse(sessions[session_id])


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除指定会话"""
    if session_id not in sessions:
        return JSONResponse({"error": "会话不存在"}, status_code=404)
    del sessions[session_id]
    return JSONResponse({"message": "会话已删除"})


# ============================================================
# 静态文件服务与根路由
# ============================================================

# 挂载静态文件目录
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    """根路由，返回前端页面"""
    with open("static/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


# ============================================================
# 启动入口
# ============================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
