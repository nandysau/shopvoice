from fastapi import FastAPI
from dotenv import load_dotenv
import os

load_dotenv()

app = FastAPI(title="ShopVoice")

@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "app": "ShopVoice",
        "db": os.getenv("DATABASE_URL", "not configured")
    }