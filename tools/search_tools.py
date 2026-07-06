"""
数据分析工具集
- DuckDuckGo 搜索
- 沙箱化 Python 代码执行
- MySQL 数据库查询 (连接池)
"""
import io
import re
import logging
import threading
import traceback
from contextlib import redirect_stdout

from langchain_core.tools import tool
from langchain_community.tools.ddg_search.tool import DuckDuckGoSearchTool
from langchain_community.utilities import SQLDatabase
from langchain_community.tools import QuerySQLDataBaseTool

from config import DB_CONFIG, SECURITY_CONFIG

logger = logging.getLogger(__name__)


# ============================================================
# 安全内置函数白名单 (替代完整 __builtins__)
# ============================================================

SAFE_BUILTINS = {
    "print": print,
    "len": len,
    "range": range,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
    "list": list,
    "dict": dict,
    "tuple": tuple,
    "set": set,
    "frozenset": frozenset,
    "sum": sum,
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "sorted": sorted,
    "reversed": reversed,
    "enumerate": enumerate,
    "zip": zip,
    "map": map,
    "filter": filter,
    "any": any,
    "all": all,
    "type": type,
    "isinstance": isinstance,
    "issubclass": issubclass,
    "hasattr": hasattr,
    "getattr": getattr,
    "repr": repr,
    "format": format,
    "chr": chr,
    "ord": ord,
    "hex": hex,
    "oct": oct,
    "bin": bin,
    "pow": pow,
    "divmod": divmod,
    "id": id,
    "hash": hash,
    "iter": iter,
    "next": next,
    "slice": slice,
    "True": True,
    "False": False,
    "None": None,
    "Exception": Exception,
    "ValueError": ValueError,
    "TypeError": TypeError,
    "KeyError": KeyError,
    "IndexError": IndexError,
    "AttributeError": AttributeError,
    "RuntimeError": RuntimeError,
    "StopIteration": StopIteration,
    "ArithmeticError": ArithmeticError,
    "ZeroDivisionError": ZeroDivisionError,
    "NotImplementedError": NotImplementedError,
    "True": True,
    "False": False,
    "None": None,
}


# ============================================================
# 1. DuckDuckGo 搜索工具
# ============================================================

_ddg = DuckDuckGoSearchTool()


@tool
def search(query: str) -> str:
    """搜索引擎。用于回答关于时事和最新资讯的问题。输入是搜索关键词。"""
    try:
        return _ddg.run(query)
    except Exception as e:
        logger.error("搜索失败: %s", e)
        return f"搜索失败: {str(e)}"


# ============================================================
# 2. 沙箱化 Python 代码执行器
# ============================================================

_FORBIDDEN_PATTERN = re.compile(
    r"(^|\s)(import\s+(os|sys|subprocess|shutil|pathlib|importlib|socket|ctypes|code|codeop|compile|compileall)"
    r"|from\s+(os|sys|subprocess|shutil|pathlib|importlib|socket|ctypes|code|codeop|compile|compileall))"
)

_DANGEROUS_CALLS = re.compile(
    r"(\bexec\s*\(|\beval\s*\(|\bcompile\s*\(|\b__import__\s*\(|\bopen\s*\(|\b__builtins__)"
)


def py_executor(code: str) -> str:
    """
    安全执行 Python 代码。
    - 限制执行时间 (30秒)
    - 限制输出长度
    - 禁止危险模块导入
    - 限制内置函数 (仅白名单)
    """
    lines = code.strip().split("\n")
    if len(lines) > SECURITY_CONFIG.max_code_lines:
        return f"错误: 代码行数 ({len(lines)}) 超过限制 ({SECURITY_CONFIG.max_code_lines} 行)"

    # 正则匹配禁止导入
    if _FORBIDDEN_PATTERN.search(code):
        return "错误: 代码包含禁止使用的模块导入"

    # 禁止危险函数调用
    if _DANGEROUS_CALLS.search(code):
        return "错误: 代码包含禁止使用的函数 (exec/eval/open/__import__)"

    output_buffer = io.StringIO()
    result_container = {"output": "", "error": None}

    def _execute():
        try:
            sandbox_globals = {"__builtins__": SAFE_BUILTINS, "__name__": "__main__"}
            with redirect_stdout(output_buffer):
                exec(code, sandbox_globals, {})
            result_container["output"] = output_buffer.getvalue()
        except Exception:
            result_container["error"] = traceback.format_exc()

    thread = threading.Thread(target=_execute, daemon=True)
    thread.start()
    thread.join(timeout=30)

    if thread.is_alive():
        return "错误: 代码执行超时 (30秒限制)"

    if result_container["error"]:
        err = result_container["error"]
        if len(err) > SECURITY_CONFIG.max_output_length:
            err = err[:SECURITY_CONFIG.max_output_length] + "\n...(已截断)"
        return f"执行错误:\n{err}"

    output = result_container["output"]
    if len(output) > SECURITY_CONFIG.max_output_length:
        full_len = len(output)
        output = output[:SECURITY_CONFIG.max_output_length] + f"\n...(输出已截断, 完整长度: {full_len} 字符)"
    return output


@tool
def python_executor(code: str) -> str:
    """执行 Python 代码。输入是合法的 Python 代码字符串。"""
    return py_executor(code)


# ============================================================
# 3. MySQL 数据库查询工具 (连接池)
# ============================================================

db_tool = None

try:
    from sqlalchemy import create_engine
    from sqlalchemy.pool import QueuePool

    engine = create_engine(
        DB_CONFIG.uri,
        poolclass=QueuePool,
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=3600,
    )
    db = SQLDatabase(engine)
    db_tool = QuerySQLDataBaseTool(db=db)
    logger.info("数据库连接池已初始化 (pool_size=5, max_overflow=10)")
except Exception as e:
    logger.error("数据库连接池初始化失败: %s", e)


@tool
def query_database(query: str) -> str:
    """查询 MySQL 数据库。输入是有效的 SQL 查询语句。"""
    if db_tool is None:
        return "错误: 数据库未连接"
    try:
        return db_tool.invoke(query)
    except Exception as e:
        logger.error("SQL 查询失败: %s", e)
        return f"SQL 查询错误: {str(e)}"


search_tool = search
code_tool = python_executor
