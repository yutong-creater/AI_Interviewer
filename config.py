"""P2 配置。llm.py 与 P1 相同，只用到对话模型部分。"""
import os
from pathlib import Path

ROOT = Path(__file__).parent
OUTPUT_DIR = ROOT / "output"

env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
EMB_BASE_URL = EMB_API_KEY = EMB_MODEL = ""  # P2 不用向量模型

QUESTIONS_PER_INTERVIEW = int(os.getenv("QUESTIONS_PER_INTERVIEW", "5"))
MAX_FOLLOWUPS = int(os.getenv("MAX_FOLLOWUPS", "2"))  # 每道主问题最多追问几次
