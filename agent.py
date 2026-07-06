import os

from langchain_core.prompts.chat import ChatPromptTemplate

from tools.search_tools import code_tool, db_tool, search_tool
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv


tools = [
    search_tool,
    code_tool,
    db_tool
]

load_dotenv()
llm = ChatOpenAI(
    api_key=os.getenv("DASHSCOPE_API_KEY"),
    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
    model="qwen3-32b",
    temperature=0,
    timeout=60
)
from langchain_classic.agents import AgentExecutor, create_openai_tools_agent
tool_desc = "\n".join([f"- {t.name}: {t.description}" for t in tools])
prompt = ChatPromptTemplate.from_messages([
    ("system", f"你是数据分析助手，请根据用户需求，使用以下工具查询数据：{tool_desc}"),
    ("user", "{input}"),
    ("assistant", "{agent_scratchpad}")
])
agent = create_openai_tools_agent(llm, tools, prompt)
agent_executor = AgentExecutor(agent=agent, tools=tools, verbose=True, handle_parsing_errors=True )


def create_agent_executor():
    """创建并返回 agent_executor 实例，供 Web 后端复用"""
    return agent_executor, tools, llm


# 7. 调用执行
if __name__ == "__main__":
    result = agent_executor.invoke({
        "input": "2026年诺贝尔物理奖获得者是谁？？"
    })
    print("=====最终回答=====")
    print(result["output"])