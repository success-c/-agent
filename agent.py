"""
数据分析 Agent 核心
LangChain create_agent + 工具注册
"""
import os
import logging

from dotenv import load_dotenv

from langchain_core.prompts.chat import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent

from tools.search_tools import search_tool, code_tool, query_database
from config import LLM_CONFIG, DB_CONFIG

load_dotenv()
logger = logging.getLogger(__name__)

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s - %(message)s"
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format=LOG_FORMAT)
# 检查 API key
api_key = os.getenv("DASHSCOPE_API_KEY")
print("LLM 模型key：", api_key)
if not api_key or api_key == "sk-your-key-here":
    logger.warning("未配置有效的 DASHSCOPE_API_KEY，请编辑 .env 文件设置真实密钥")
    api_key = "sk-test-placeholder"

llm = ChatOpenAI(
    api_key=api_key,
    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
    model="qwen3-32b",
    temperature=0.0,
    timeout=120,
    max_retries=3,
)

tools = [search_tool, code_tool]
if DB_CONFIG.password:
    tools.append(query_database)
    logger.info("数据库工具已加载")
else:
    logger.warning("数据库密码未配置，跳过数据库工具")

# 创建 Agent (LangChain 1.x 新 API)
agent = create_agent(
    model=llm, tools=tools,
)


def create_agent_executor():
    return agent, tools, llm


if __name__ == "__main__":
    from langchain_core.messages import HumanMessage
    result = agent.invoke({"messages": [HumanMessage(content="用 Python 计算 1+2+3+...+100 的结果")]})
    messages = result.get("messages", [])
    for msg in messages:
        if hasattr(msg, "content") and msg.content and getattr(msg, "type", "") == "ai":
            print("=====最终回答=====")
            print(msg.content)
