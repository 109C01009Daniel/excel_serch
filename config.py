"""
設定檔
"""

import os
from dotenv import load_dotenv

load_dotenv()

# Ollama API 設定（舊版 requests 直連，保留供相容）
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://211.72.136.45:8083/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.3:70b")
OLLAMA_HEADERS = {}

# LangChain / LangGraph 用的 LLM 設定
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://211.72.136.45:8083")
OLLAMA_CLIENT_KWARGS = {"timeout": 300}
OLLAMA_NUM_CTX = 4096   # H100 系統 RAM 有限，限制 context 避免 OOM

# MariaDB 連線設定（重用 excel_bosch 的資料庫）
DB_CONFIG = {
    'host': os.environ.get("DB_HOST", "localhost"),
    'port': int(os.environ.get("DB_PORT", 3306)),
    'user': os.environ.get("DB_USER", "root"),
    'password': os.environ.get("DB_PASSWORD", ""),
    'database': os.environ.get("DB_NAME", "excel_search"),
    'charset': 'utf8mb4',
    'unix_socket': os.environ.get("DB_UNIX_SOCKET", "/run/mysqld/mysqld.sock"),
    'autocommit': False,
    'use_unicode': True,
    'collation': 'utf8mb4_unicode_ci'
}

# Excel 檔案根目錄
SHAREPOINT_DIR = "/var/www/html/cctai.com/product/excel_bosch/Sharepoint"

# 搜尋設定
CANDIDATE_FILE_LIMIT = 10    # SQL 搜尋最多回傳幾個候選檔案
MAX_ROWS_PER_SHEET = 1000    # 每個 Sheet 最多讀幾列（避免記憶體爆炸）
MAX_SHEETS_PER_FILE = 10     # 每個檔案最多讀幾個 Sheet
MAX_CELL_VALUE_LEN = 500     # 單一儲存格最大長度
