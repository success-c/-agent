/**
 * 数据分析 Agent - Vue 3 前端应用
 * CDN 模式，Options API
 */

const { createApp, nextTick } = Vue;

// ============================================================
// Markdown 配置
// ============================================================

marked.setOptions({
    breaks: true,
    gfm: true,
    highlight: function(code, lang) {
        if (lang && hljs.getLanguage(lang)) {
            return hljs.highlight(code, { language: lang }).value;
        }
        return hljs.highlightAuto(code).value;
    }
});

// ============================================================
// Vue 应用
// ============================================================

const app = createApp({
    data() {
        return {
            sessions: [],
            currentSessionId: null,
            currentMessages: [],

            inputText: "",
            isSending: false,

            streamStatus: null,         // "thinking" | "tool_running" | "answering" | null
            _streamingMsgIndex: -1,
            _collapsedTools: {},       // { msgId_idx: true }
        };
    },

    computed: {
        statusText() {
            const map = {
                thinking: "思考中...",
                tool_running: "调用工具中...",
                answering: "生成回答中...",
            };
            return map[this.streamStatus] || "处理中...";
        },
    },

    methods: {
        // ============================================================
        // 会话管理
        // ============================================================

        newChat() {
            const session = {
                id: this.generateSessionId(),
                title: "新对话",
                createdAt: new Date().toISOString(),
                messageCount: 0,
                messages: [],
            };
            this.sessions.unshift(session);
            this.currentSessionId = session.id;
            this.currentMessages = session.messages;
            this.saveToLocalStorage();
        },

        async switchSession(sessionId) {
            this.currentSessionId = sessionId;
            const session = this.sessions.find(s => s.id === sessionId);
            if (!session) return;
            if (session.messages.length > 0) {
                this.currentMessages = session.messages;
            } else {
                await this.loadSessionMessages(sessionId);
            }
            this.scrollToBottom();
        },

        async deleteSession(sessionId) {
            const idx = this.sessions.findIndex(s => s.id === sessionId);
            if (idx !== -1) this.sessions.splice(idx, 1);
            if (this.currentSessionId === sessionId) {
                if (this.sessions.length > 0) {
                    this.currentSessionId = this.sessions[0].id;
                    this.currentMessages = this.sessions[0].messages;
                } else {
                    this.currentSessionId = null;
                    this.currentMessages = [];
                }
            }
            this.saveToLocalStorage();
            fetch("/api/sessions/" + sessionId, { method: "DELETE" }).catch(() => {});
        },

        // ============================================================
        // 消息发送
        // ============================================================

        sendMessage() {
            const text = this.inputText.trim();
            if (!text || this.isSending) return;

            if (!this.currentSessionId) {
                this.newChat();
            }

            this.inputText = "";
            this.isSending = true;
            this.streamStatus = "thinking";

            this.addMessage("user", text);
            this._streamingMsgIndex = this.addMessage("assistant", "", "streaming");

            const session = this.sessions.find(s => s.id === this.currentSessionId);
            if (session && session.title === "新对话") {
                session.title = text.substring(0, 50);
            }

            this.startSSEConnection(text);
        },

        sendQuick(text) {
            this.inputText = text;
            this.sendMessage();
        },

        addMessage(role, content, status = "done") {
            const idx = this.currentMessages.length;
            const msg = {
                id: this.generateId(),
                role, content, status,
                timestamp: new Date().toISOString(),
            };
            // 助手消息预留工具输出槽位
            if (role === "assistant") {
                msg._toolOutputs = [];
            }
            this.currentMessages.push(msg);
            const session = this.sessions.find(s => s.id === this.currentSessionId);
            if (session) session.messageCount = session.messages.length;
            this.scrollToBottom();
            return idx;
        },

        // ============================================================
        // SSE 连接
        // ============================================================

        async startSSEConnection(message) {
            let answerBuffer = "";

            try {
                const response = await fetch("/api/chat", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ message, session_id: this.currentSessionId }),
                });

                if (!response.ok) throw new Error(`HTTP ${response.status}`);

                const reader = response.body.getReader();
                const decoder = new TextDecoder();
                let rawBuffer = "";

                while (true) {
                    const { done, value } = await reader.read();
                    if (done) break;

                    rawBuffer += decoder.decode(value, { stream: true });
                    const lines = rawBuffer.split("\n");
                    rawBuffer = lines.pop();

                    let currentEvent = null;
                    for (const line of lines) {
                        if (line.startsWith("event: ")) {
                            currentEvent = line.slice(7).trim();
                        } else if (line.startsWith("data: ") && currentEvent) {
                            try {
                                const data = JSON.parse(line.slice(6));
                                switch (currentEvent) {
                                    case "metadata":
                                        if (data.session_id && data.session_id !== this.currentSessionId) {
                                            this.currentSessionId = data.session_id;
                                            if (!this.sessions.find(s => s.id === data.session_id)) {
                                                this.sessions.unshift({
                                                    id: data.session_id,
                                                    title: "新对话",
                                                    createdAt: new Date().toISOString(),
                                                    messageCount: this.currentMessages.length,
                                                    messages: this.currentMessages,
                                                });
                                            }
                                        }
                                        break;

                                    case "thinking_start":
                                        this.streamStatus = "thinking";
                                        break;

                                    case "tool_start":
                                        this.streamStatus = "tool_running";
                                        this._addToolPlaceholder(data.tool_name);
                                        break;

                                    case "tool_end":
                                        this._fillToolOutput(data.tool_name, data.output);
                                        break;

                                    case "token":
                                        // 流式逐字输出
                                        answerBuffer += data.content;
                                        this.streamStatus = "answering";
                                        const msg = this._streamingMsg();
                                        if (msg) {
                                            msg.content = answerBuffer;
                                        }
                                        break;

                                    case "answer":
                                        if (data.content) {
                                            this._setStreamingContent(data.content);
                                        }
                                        this._markStreamingDone();
                                        break;

                                    case "done":
                                        if (!this._isStreamingDone()) {
                                            this._markStreamingDone();
                                        }
                                        break;

                                    case "error":
                                        this._finishStreaming("**错误**: " + data.message, "error");
                                        break;
                                }
                            } catch (e) {
                                console.warn("SSE 解析失败:", currentEvent);
                            }
                            currentEvent = null;
                        }
                    }
                }
            } catch (error) {
                this._finishStreaming("**错误**: " + error.message, "error");
            } finally {
                this.isSending = false;
                this.streamStatus = null;
                this._streamingMsgIndex = -1;
                this.saveToLocalStorage();
            }
        },

        // ============================================================
        // 流式消息辅助方法
        // ============================================================// 流式消息辅助方法
        // ============================================================

        _streamingMsg() {
            const idx = this._streamingMsgIndex;
            if (idx >= 0 && idx < this.currentMessages.length) {
                return this.currentMessages[idx];
            }
            return null;
        },

        _addToolPlaceholder(name) {
            // 新工具自动展开（正在运行中）
            const msg = this._streamingMsg();
            if (msg && msg._toolOutputs) {
                const idx = msg._toolOutputs.length;
                this._collapsedTools[msg.id + "_" + idx] = true;
                msg._toolOutputs.push({ name, output: "", status: "running" });
            }
            this.scrollToBottom();
        },

        _fillToolOutput(name, output) {
            const msg = this._streamingMsg();
            if (msg && msg._toolOutputs) {
                // 从后往前找第一个 name 匹配且 status=running 的
                for (let i = msg._toolOutputs.length - 1; i >= 0; i--) {
                    if (msg._toolOutputs[i].name === name && msg._toolOutputs[i].status === "running") {
                        msg._toolOutputs[i].output = output;
                        msg._toolOutputs[i].status = "done";
                        // 完成后自动收起
                        this._collapsedTools[msg.id + "_" + i] = true;
                        break;
                    }
                }
            }
            this.scrollToBottom();
        },

        _isStreamingDone() {
            const msg = this._streamingMsg();
            return msg && msg.status === "done";
        },

        _finishStreaming(content, status = "done") {
            const idx = this._streamingMsgIndex;
            if (idx >= 0 && idx < this.currentMessages.length) {
                if (content) this.currentMessages[idx].content = content;
                this.currentMessages[idx].status = status;
            }
            this.streamStatus = null;
            this.scrollToBottom();
        },

        // ============================================================
        // Markdown 渲染
        // ============================================================

        renderMarkdown(text) {
            if (!text) return "";
            try {
                const html = marked.parse(text);
                nextTick(() => this.highlightCode());
                return html;
            } catch (e) {
                return text;
            }
        },

        highlightCode() {
            try {
                document.querySelectorAll(".message-content pre code").forEach(block => {
                    if (!block.dataset.highlighted) {
                        hljs.highlightElement(block);
                        block.dataset.highlighted = "true";
                    }
                });
            } catch (e) { /* ignore */ }
        },

        // ============================================================
        // 输入处理
        // ============================================================

        handleKeydown(e) {
            if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                this.sendMessage();
            }
        },

        scrollToBottom() {
            nextTick(() => {
                const list = this.$refs.messageList;
                if (list) list.scrollTop = list.scrollHeight;
            });
        },

        generateId() {
            return "msg_" + Date.now() + "_" + Math.random().toString(36).substring(2, 8);
        },

        generateSessionId() {
            return "sess_" + Date.now() + "_" + Math.random().toString(36).substring(2, 8);
        },

        // ============================================================
        
        isToolCollapsed(msgId, idx) {
            return !!this._collapsedTools[msgId + '_' + idx];
        },

        toggleToolResult(msgId, idx) {
            const key = msgId + '_' + idx;
            this._collapsedTools[key] = !this._collapsedTools[key];
        },

        // ============================================================
        // 从后端加载会话消息
        // ============================================================

        async loadSessionMessages(sessionId) {
            try {
                const response = await fetch("/api/sessions/" + sessionId);
                if (!response.ok) return;
                const data = await response.json();
                const session = this.sessions.find(s => s.id === sessionId);
                if (session && data.messages) {
                    session.messages = data.messages.map(m => ({
                        ...m,
                        status: "done",
                    }));
                    session.messageCount = data.messages.length;
                    if (sessionId === this.currentSessionId) {
                        this.currentMessages = session.messages;
                    }
                }
            } catch (e) {
                console.warn("加载会话消息失败:", e);
            }
        },

        // ============================================================
        // localStorage 缓存
        // ============================================================

        saveToLocalStorage() {
            try {
                const meta = this.sessions.map(s => ({
                    id: s.id, title: s.title,
                    createdAt: s.createdAt, messageCount: s.messageCount,
                }));
                localStorage.setItem("agent_sessions_meta", JSON.stringify(meta));
                if (this.currentSessionId) {
                    localStorage.setItem("agent_current_session_id", this.currentSessionId);
                }
            } catch (e) { /* ignore */ }
        },

        loadFromLocalStorage() {
            try {
                const meta = JSON.parse(localStorage.getItem("agent_sessions_meta") || "[]");
                const currentSessionId = localStorage.getItem("agent_current_session_id");
                if (meta.length > 0) {
                    this.sessions = meta.map(m => ({
                        id: m.id, title: m.title,
                        createdAt: m.createdAt, messageCount: m.messageCount,
                        messages: [],
                    }));
                    if (currentSessionId && this.sessions.find(s => s.id === currentSessionId)) {
                        this.currentSessionId = currentSessionId;
                        this.currentMessages = this.sessions.find(s => s.id === currentSessionId).messages;
                    } else if (this.sessions.length > 0) {
                        this.currentSessionId = this.sessions[0].id;
                        this.currentMessages = this.sessions[0].messages;
                    }
                }
            } catch (e) { /* ignore */ }
        },

        async syncSessionsFromBackend() {
            try {
                const response = await fetch("/api/sessions");
                if (!response.ok) return;
                const backendSessions = await response.json();

                const mergedMap = {};
                for (const s of this.sessions) {
                    mergedMap[s.id] = { ...s };
                }
                for (const bs of backendSessions) {
                    if (mergedMap[bs.id]) {
                        mergedMap[bs.id].title = bs.title || mergedMap[bs.id].title;
                        mergedMap[bs.id].messageCount = bs.message_count || mergedMap[bs.id].messageCount;
                    } else {
                        mergedMap[bs.id] = {
                            id: bs.id, title: bs.title,
                            createdAt: bs.created_at, messageCount: bs.message_count,
                            messages: [],
                        };
                    }
                }

                this.sessions = backendSessions.map(bs => mergedMap[bs.id]);

                if (this.currentSessionId) {
                    await this.loadSessionMessages(this.currentSessionId);
                } else if (this.sessions.length > 0) {
                    this.currentSessionId = this.sessions[0].id;
                    await this.loadSessionMessages(this.currentSessionId);
                }
            } catch (e) {
                console.warn("后端同步失败:", e);
            }
        },
    },

    // ============================================================
    // 生命周期
    // ============================================================

    created() {
        this.loadFromLocalStorage();
        this.syncSessionsFromBackend().then(() => {
            if (this.sessions.length === 0) this.newChat();
        });
    },

    mounted() {
        this.scrollToBottom();
        const textarea = this.$refs.inputBox;
        if (textarea) {
            textarea.addEventListener("input", () => {
                textarea.style.height = "auto";
                textarea.style.height = Math.min(textarea.scrollHeight, 120) + "px";
            });
        }
    },
});

app.mount("#app");
