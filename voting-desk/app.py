"""The Databricks app: a page to ask the desk for a view, and an agent endpoint at /invocations."""
import os
import re
import threading
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from voting_desk.agents import CHALLENGER_MODEL, VOTER_MODEL, VOTERS
from voting_desk.desk import as_text, run
from voting_desk.llm import DatabricksModel
from voting_desk.store import SqlStore

app = FastAPI(title="Voting Desk")
jobs: dict[str, dict] = {}
one_at_a_time = threading.Lock()      # a decision makes up to 19 model calls


@lru_cache(maxsize=1)
def desk():
    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient()
    return (SqlStore(w, os.environ["WAREHOUSE_ID"], os.environ["BRONZE_SCHEMA"], os.environ["DESK_SCHEMA"]),
            DatabricksModel(w))


class Ask(BaseModel):
    direction: str


class Invocation(BaseModel):
    input: list[dict[str, Any]]


@app.get("/", response_class=HTMLResponse)
def page():
    return (Path(__file__).parent / "page.html").read_text()


@app.get("/api/about")
def about():
    return {"agents": {a: t for a, (t, _) in VOTERS.items()}, "voter_model": VOTER_MODEL, "challenger_model": CHALLENGER_MODEL}


@app.post("/api/runs", status_code=202)
def start(body: Ask):
    if body.direction not in ("long", "short"):
        raise HTTPException(400, "direction must be long or short")
    if not one_at_a_time.acquire(blocking=False):
        raise HTTPException(409, "The desk is already working on a decision. Try again in a minute.")
    job_id = uuid.uuid4().hex
    job = jobs[job_id] = {"status": "running", "step": "Reading the Bronze table"}
    for old in list(jobs)[:-20]:
        del jobs[old]

    def work():
        try:
            store, llm = desk()
            result = run(store, llm, direction=body.direction, progress=lambda s: job.update(step=s))
            job.update(status="done", result=result)
        except Exception as e:  # noqa: BLE001 - shown on the page
            job.update(status="failed", error=f"{type(e).__name__}: {e}"[:600])
        finally:
            one_at_a_time.release()

    threading.Thread(target=work, daemon=True).start()
    return {"id": job_id}


@app.get("/api/runs/{job_id}")
def status(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "unknown run")
    return jobs[job_id]


@app.post("/invocations")
def invocations(body: Invocation):
    """Agent-style call: the last message must name exactly one direction, long or short."""
    text = str(body.input[-1].get("content", "")) if body.input else ""
    named = {("long" if w in ("long", "buy") else "short") for w in re.findall(r"\b(long|buy|short|sell)\b", text.lower())}
    if len(named) != 1:
        answer = "Ask me about one GBP/USD trade, for example: 'What does the desk think of a long GBP/USD trade?'"
    elif not one_at_a_time.acquire(blocking=False):
        raise HTTPException(409, "The desk is already working on a decision.")
    else:
        try:
            store, llm = desk()
            answer = as_text(run(store, llm, direction=named.pop()))
        finally:
            one_at_a_time.release()
    return {"output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": answer}]}]}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("DATABRICKS_APP_PORT", "8000")))
