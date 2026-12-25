"""Settings, read from the environment or a .env file."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    groq_key: str = ""
    model: str = "openai/gpt-oss-120b"
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    database_path: str = "undisputed.db"


def load_settings() -> Settings:
    load_dotenv()
    get = os.environ.get
    return Settings(
        groq_key=get("GROQ_API_KEY", ""),
        model=get("GROQ_MODEL") or "openai/gpt-oss-120b",
        razorpay_key_id=get("RAZORPAY_KEY_ID", ""),
        razorpay_key_secret=get("RAZORPAY_KEY_SECRET", ""),
        razorpay_webhook_secret=get("RAZORPAY_WEBHOOK_SECRET", ""),
        database_path=get("DATABASE_PATH") or "undisputed.db",
    )
