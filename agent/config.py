"""Settings, read from environment variables (or a local .env file)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# Any Pydantic AI model string, e.g. "groq:openai/gpt-oss-120b" or "google-gla:gemini-2.5-flash".
MODEL = os.getenv("MODEL", "groq:openai/gpt-oss-120b")
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
KB_PATH = ROOT / "knowledge_base" / "restaurant_kb.md"
TIMEZONE = os.getenv("RESTAURANT_TIMEZONE", "Asia/Karachi")
BOOKING_MINUTES = 90
MAX_DAYS_AHEAD = 30
MAX_ITEM_QUANTITY = 20
MIN_DELIVERY_ORDER = 1000
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
