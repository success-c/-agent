"""
集中配置管理
"""
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class LLMConfig:
    api_key: str
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model: str = "qwen3-32b"
    temperature: float = 0.0
    timeout: int = 120


@dataclass(frozen=True)
class DatabaseConfig:
    user: str
    password: str
    host: str = "127.0.0.1"
    port: int = 3306
    name: str = "blob"

    @property
    def uri(self) -> str:
        return f"mysql+pymysql://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"


@dataclass(frozen=True)
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: list = None

    def __post_init__(self):
        if self.cors_origins is None:
            raw = os.getenv("CORS_ORIGINS", "")
            self.__dict__["cors_origins"] = [o.strip() for o in raw.split(",") if o.strip()] if raw else ["*"]


@dataclass(frozen=True)
class SecurityConfig:
    max_output_length: int = 2000
    max_code_lines: int = 200
    forbidden_imports: tuple = ("os", "sys", "subprocess", "shutil", "pathlib", "importlib")


# 全局配置实例
LLM_CONFIG = LLMConfig(
    api_key=os.getenv("DASHSCOPE_API_KEY", ""),
)

DB_CONFIG = DatabaseConfig(
    user=os.getenv("DB_USER", "root"),
    password=os.getenv("DB_PASSWORD", ""),
    host=os.getenv("DB_HOST", "127.0.0.1"),
    port=int(os.getenv("DB_PORT", "3306")),
    name=os.getenv("DB_NAME", "blob"),
)

SERVER_CONFIG = ServerConfig(
    host=os.getenv("SERVER_HOST", "0.0.0.0"),
    port=int(os.getenv("SERVER_PORT", "8000")),
)

SECURITY_CONFIG = SecurityConfig()

