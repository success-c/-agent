from langchain_community.tools import Tool
from langchain_community.tools.ddg_search.tool import DuckDuckGoSearchTool
import os
from dotenv import load_dotenv
load_dotenv()

search = DuckDuckGoSearchTool()
search_tool = Tool(
    name="search",
    func=search.run,
    description="a search engine. useful for when you need to answer questions about current events. input is a search query.",
)


def py_executor(code):
    """Execute python code. input is a python code."""
    import io
    import sys
    from contextlib import redirect_stdout
    f = io.StringIO()
    try:
        with redirect_stdout(f):
            exec(code)
        print(f.getvalue())
        return f.getvalue()
    except Exception as e:
        return f"Error: {str(e)}"



code_tool = Tool(
    name='PythonExecutor',
    func=py_executor,
    description="a python executor. useful for when you need to run python code. input is a python code.",
)

from langchain_community.utilities import SQLDatabase
from langchain_community.tools import QuerySQLDataBaseTool

# 格式：mysql+pymysql://用户名:密码@本地地址:端口/数据库名
db_uri = f"mysql+pymysql://{os.getenv('DB_USER')}:{os.getenv('DB_PASSWORD')}@{os.getenv('DB_HOST')}:{os.getenv('DB_PORT')}/{os.getenv('DB_NAME')}"
db = SQLDatabase.from_uri(db_uri)
db_tool = QuerySQLDataBaseTool(db=db)