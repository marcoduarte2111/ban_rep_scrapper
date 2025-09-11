# fastapi/app.py
import os
from typing import List, Dict, Any
from datetime import datetime
from zoneinfo import ZoneInfo

import pymysql
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# ----- DB config (from env) -----
DB_HOST = os.environ["DB_HOST"]
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ["DB_NAME"]
TABLE   = os.environ.get("DB_TABLE", "dólar")  # quoted in SQL

# ----- FastAPI -----
app = FastAPI(title="Dólar API", version="1.0")

class DateRange(BaseModel):
    start: str = Field(..., description="ISO datetime, e.g. '2025-09-10 18:00' or '2025-09-10T18:00:00-05:00'")
    end:   str = Field(..., description="ISO datetime")

def _to_epoch_ms(dt_str: str) -> int:
    """
    Parse an ISO-like datetime string. If no timezone is present, assume America/Bogota.
    Return milliseconds since epoch (int).
    """
    # accept "YYYY-MM-DD HH:MM[:SS]" or full ISO "YYYY-MM-DDTHH:MM:SS±HH:MM"
    try:
        # fromisoformat supports both " " and "T"
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid datetime format: {dt_str}") from e

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo("America/Bogota"))
    return int(dt.timestamp() * 1000)

def _conn():
    return pymysql.connect(
        host=DB_HOST, port=DB_PORT, user=DB_USER,
        password=DB_PASS, database=DB_NAME, autocommit=True
    )

@app.get("/health")
def health():
    return {"ok": True}

@app.post("/query")
def query_range(r: DateRange) -> List[Dict[str, Any]]:
    start_ms = _to_epoch_ms(r.start)
    end_ms   = _to_epoch_ms(r.end)
    if end_ms < start_ms:
        raise HTTPException(status_code=400, detail="end must be >= start")

    sql = f"SELECT fechahora, valor FROM `{TABLE}` WHERE fechahora BETWEEN %s AND %s ORDER BY fechahora"
    with _conn() as conn, conn.cursor() as cur:
        cur.execute(sql, (start_ms, end_ms))
        rows = cur.fetchall()

    return [{"fechahora": int(a), "valor": float(b)} for (a, b) in rows]
