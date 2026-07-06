/**
 * 数据分析 Agent - Vue 3 前端应用
 * CDN 模式，Options API
 */

const { createApp, reactive, ref, computed, nextTick, watch } = Vue;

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
            // 会话管理
            sessions: [],
            currentSessionId: null,

            // 当前会话消息
            currentMessages: [],

            // 输入
            inputText: '',
            isSending: false,

            // 流式状态
            streamStatus: null,  // 'thinking' | 'tool_running' | 'answering' | null
            streamingContent: '',
            streamingToolCalls: [],
            expandedTools: {},       // { msgId_idx: true/false }
        };
    },

    computed: {
        currentSession() {
            return this.sessions.find(s => s.id === this.currentSessionId) || null;
        }
    },

    methods: {
        // ============================================================
        // 会话管理
        // ============================================================

        newChat() {
            const session = reactive({
                id: this.generateId(),
                title: '新对话',
                createdAt: new Date().toISOString(),
                messageCount: 0,
                messages: []
            });
            this.sessions.unshift(session);
            this.currentSessionId = session.id;
            this.currentMessages = session.messages;
            this.saveToLocalStorage();
        },

        switchSession(sessionId) {
            this.currentSessionId = sessionId;
            const session = this.sessions.find(s => s.id === sessionId);
            if (session) {
                this.currentMessages = session.messages;
            }
            this.scrollToBottom();
        },

        deleteSession(sessionId) {
            const idx = this.sessions.findIndex(s => s.id === sessionId);
            if (idx !== -1) {
                this.sessions.splice(idx, 1);
            }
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
        },

        // ============================================================
        // 消息发送
        // ============================================================

        sendMessage() {
            const text = this.inputText.trim();
            if (!text || this.isSending) return;

            // 如果没有当前会话，自动创建
            if (!this.currentSessionId) {
                this.newChat();
            }

            this.inputText = '';
            this.isSending = true;
            this.streamingContent = '';
            this.streamingToolCalls = [];
            this.streamStatus = 'thinking';

            // 添加用户消息
            this.addMessage('user', text);

            // 添加助手消息占位
            const assistantMsg = this.addMessage('assistant', '', 'streaming');

            // 更新会话标题
            const session = this.sessions.find(s => s.id === this.currentSessionId);
            if (session && session.title === '新对话') {
                session.title = text.substring(0, 50);
            }

            // 发起 SSE 请求
            this.startSSEConnection(text, assistantMsg.id);
        },

        sendQuick(text) {
            this.inputText = text;
            this.sendMessage();
        },

        addMessage(role, content, status = 'done') {
            const msg = reactive({
                id: this.generateId(),
                role: role,
                content: content,
                status: status,
                timestamp: new Date().toISOString(),
                tool_calls: []
            });
            this.currentMessages.push(msg);

            // 更新消息计数
            const session = this.sessions.find(s => s.id === this.currentSessionId);
            if (session) {
                session.messageCount = session.messages.length;
            }

            this.scrollToBottom();
            return msg;
        },

        // ============================================================
        // SSE 连接
        // ============================================================

        async startSSEConnection(message, msgId) {
            try {
                const response = await fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        message: message,
                        session_id: this.currentSessionId
                    })
                });

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
                }

                const reader = response.body.getReader();
                const decoder = new TextDecoder();
                let buffer = '';

                while (true) {
                    const { done, value } = await reader.read();
                    if (done) break;

                    buffer += decoder.decode(value, { stream: true });
                    const lines = buffer.split('\n');
                    buffer = lines.pop(); // 保留不完整行

                    let currentEvent = null;
                    for (const line of lines) {
                        if (line.startsWith('event: ')) {
                            currentEvent = line.slice(7).trim();
                        } else if (line.startsWith('data: ') && currentEvent) {
                            try {
                                const data = JSON.parse(line.slice(6));
                                this.handleSSEEvent(currentEvent, data, msgId);
                            } catch (e) {
                                console.warn('SSE data 解析失败:', line.slice(6));
                            }
                            currentEvent = null;
                        }
                    }
                }
            } catch (error) {
                this.handleSSEEvent('error', { message: error.message }, msgId);
            } finally {
                this.isSending = false;
                this.streamStatus = null;
                this.streamingContent = '';
                this.streamingToolCalls = [];
                this.saveToLocalStorage();
            }
        },

        // ============================================================
        // SSE 事件处理
        // ============================================================

        handleSSEEvent(eventType, data, msgId) {
            const msg = this.findMessage(msgId);

            switch (eventType) {
                case 'metadata':
                    // 更新 session_id（如果后端创建了新会话）
                    if (data.session_id && data.session_id !== this.currentSessionId) {
                        this.currentSessionId = data.session_id;
                        // 确保会话列表中有这个 session
                        if (!this.sessions.find(s => s.id === data.session_id)) {
                            const session = reactive({
                                id: data.session_id,
                                title: '新对话',
                                createdAt: new Date().toISOString(),
                                messageCount: this.currentMessages.length,
                                messages: this.currentMessages
                            });
                            this.sessions.unshift(session);
                            this.currentMessages = session.messages;
                        }
                    }
                    break;

                case 'thinking_start':
                    this.streamStatus = 'thinking';
                    break;

                case 'token':
                    // 追加 token 到流式内容
                    this.streamingContent += data.content;
                    if (msg) {
                        msg.content = this.streamingContent;
                    }
                    this.streamStatus = 'answering';
                    this.scrollToBottom();
                    break;

                case 'tool_call_decision':
                    // LLM 决定调用工具（仅记录，不展示）
                    console.log('工具调用决策:', data.name, data.args);
                    break;

                case 'tool_start':
                    this.streamStatus = 'tool_running';
                    const newTool = reactive({
                        name: data.tool_name,
                        input: data.input,
                        output: null,
                        status: 'running'
                    });
                    this.streamingToolCalls.push(newTool);
                    if (msg) {
                        msg.tool_calls = [...this.streamingToolCalls];
                        // 默认展开新添加的工具步骤
                        this.expandedTools[`${msgId}_${this.streamingToolCalls.length - 1}`] = true;
                    }
                    this.scrollToBottom();
                    break;

                case 'tool_end':
                    // 更新工具执行结果
                    for (let i = this.streamingToolCalls.length - 1; i >= 0; i--) {
                        if (this.streamingToolCalls[i].name === data.tool_name && this.streamingToolCalls[i].status === 'running') {
                            this.streamingToolCalls[i].output = data.output;
                            this.streamingToolCalls[i].status = 'done';
                            break;
                        }
                    }
                    if (msg) {
                        msg.tool_calls = [...this.streamingToolCalls];
                    }
                    this.scrollToBottom();
                    break;

                case 'answer':
                    // 最终完整回答
                    if (msg) {
                        msg.content = data.content;
                        msg.status = 'done';
                    }
                    this.streamStatus = null;
                    this.scrollToBottom();
                    break;

                case 'done':
                    if (msg) {
                        msg.status = 'done';
                    }
                    this.streamStatus = null;
                    // 重新高亮代码
                    this.highlightCode();
                    break;

                case 'error':
                    if (msg) {
                        msg.content = `**错误**: ${data.message}`;
                        msg.status = 'error';
                    }
                    this.streamStatus = null;
                    break;
            }
        },

        findMessage(msgId) {
            return this.currentMessages.find(m => m.id === msgId);
        },

        // ============================================================
        // 工具步骤折叠
        // ============================================================

        toggleToolStep(msgId, idx) {
            const key = `${msgId}_${idx}`;
            this.expandedTools[key] = !this.expandedTools[key];
        },

        isToolExpanded(msgId, idx) {
            const key = `${msgId}_${idx}`;
            return this.expandedTools[key] || false;
        },

        // ============================================================
        // Markdown 渲染
        // ============================================================

        renderMarkdown(text) {
            if (!text) return '';
            try {
                const html = marked.parse(text);
                // 异步高亮代码块
                nextTick(() => this.highlightCode());
                return html;
            } catch (e) {
                return text;
            }
        },

        highlightCode() {
            try {
                document.querySelectorAll('.message-content pre code').forEach(block => {
                    if (!block.dataset.highlighted) {
                        hljs.highlightElement(block);
                        block.dataset.highlighted = 'true';
                    }
                });
            } catch (e) {
                console.warn('代码高亮失败:', e);
            }
        },

        // ============================================================
        // 输入处理
        // ============================================================

        handleKeydown(e) {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                this.sendMessage();
            }
            // Shift+Enter 换行（textarea 默认行为）
        },

        // ============================================================
        // 辅助方法
        // ============================================================

        scrollToBottom() {
            nextTick(() => {
                const list = this.$refs.messageList;
                if (list) {
                    list.scrollTop = list.scrollHeight;
                }
            });
        },

        generateId() {
            return 'msg_' + Date.now() + '_' + Math.random().toString(36).substring(2, 8);
        },

        // ============================================================
        // localStorage 会话持久化
        // ============================================================

        saveToLocalStorage() {
            try {
                // 保存会话列表元信息
                const meta = this.sessions.map(s => ({
                    id: s.id,
                    title: s.title,
                    createdAt: s.createdAt,
                    messageCount: s.messageCount
                }));
                localStorage.setItem('agent_sessions_meta', JSON.stringify(meta));

                // 保存当前会话的完整消息
                if (this.currentSessionId) {
                    const session = this.sessions.find(s => s.id === this.currentSessionId);
                    if (session) {
                        localStorage.setItem('agent_current_session_id', this.currentSessionId);
                        localStorage.setItem('agent_current_messages', JSON.stringify(session.messages));
                    }
                }

                // 保存所有会话的完整消息（按需）
                const allMessages = {};
                this.sessions.forEach(s => {
                    allMessages[s.id] = JSON.parse(JSON.stringify(s.messages));
                });
                localStorage.setItem('agent_all_messages', JSON.stringify(allMessages));
            } catch (e) {
                console.warn('localStorage 保存失败:', e);
            }
        },

        loadFromLocalStorage() {
            try {
                const meta = JSON.parse(localStorage.getItem('agent_sessions_meta') || '[]');
                const allMessages = JSON.parse(localStorage.getItem('agent_all_messages') || '{}');
                const currentSessionId = localStorage.getItem('agent_current_session_id');

                if (meta.length > 0) {
                    this.sessions = meta.map(m => reactive({
                        id: m.id,
                        title: m.title,
                        createdAt: m.createdAt,
                        messageCount: m.messageCount,
                        messages: reactive(allMessages[m.id] || [])
                    }));

                    // 恢复当前会话
                    if (currentSessionId && this.sessions.find(s => s.id === currentSessionId)) {
                        this.currentSessionId = currentSessionId;
                        this.currentMessages = this.sessions.find(s => s.id === currentSessionId).messages;
                    } else if (this.sessions.length > 0) {
                        this.currentSessionId = this.sessions[0].id;
                        this.currentMessages = this.sessions[0].messages;
                    }
                }
            } catch (e) {
                console.warn('localStorage 加载失败:', e);
            }
        },

        // ============================================================
        // 从后端同步会话
        // ============================================================

        async syncSessionsFromBackend() {
            try {
                const response = await fetch('/api/sessions');
                if (response.ok) {
                    const backendSessions = await response.json();
                    // 合合后端会话数据（后端可能有前端不存在的会话）
                    for (const bs of backendSessions) {
                        if (!this.sessions.find(s => s.id === bs.id)) {
                            this.sessions.push(reactive({
                                id: bs.id,
                                title: bs.title,
                                createdAt: bs.created_at,
                                messageCount: bs.message_count,
                                messages: reactive([])
                            }));
                        }
                    }
                }
            } catch (e) {
                // 后端不可用时忽略
            }
        }
    },

    // ============================================================
    // 生命周期
    // ============================================================

    created() {
        this.loadFromLocalStorage();
        this.syncSessionsFromBackend();

        // 如果没有会话，创建一个默认的
        if (this.sessions.length === 0) {
            this.newChat();
        }
    },

    mounted() {
        this.scrollToBottom();

        // 自动调整 textarea 高度
        const textarea = this.$refs.inputBox;
        if (textarea) {
            textarea.addEventListener('input', () => {
                textarea.style.height = 'auto';
                textarea.style.height = Math.min(textarea.scrollHeight, 120) + 'px';
            });
        }
    }
});

app.mount('#app');
