import asyncio
import csv
import io
from collections.abc import AsyncIterable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header
from fastapi.responses import Response, StreamingResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

from app.schemas.response import DEFAULT_RESPONSES

stream_api = APIRouter(prefix="/stream", tags=["Streaming"], responses=DEFAULT_RESPONSES)


# --- Stream JSON Lines ---
# When the return type is AsyncIterable[PydanticModel], FastAPI turns each item into one JSON line.


class LogEntry(BaseModel):
    id: int
    message: str


@stream_api.get("/json-lines")
async def stream_json_lines() -> AsyncIterable[LogEntry]:
    for i in range(10):
        await asyncio.sleep(0.1)
        yield LogEntry(id=i, message=f"Event {i} processed")


# --- StreamingResponse ---
# Low-level way: build the response by hand and stream plain text or bytes.
@stream_api.get(
    "/csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
async def stream_csv():
    async def generate():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["id", "name", "score"])
        for i in range(100):
            writer.writerow([i, f"user_{i}", i * 10])
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

    return StreamingResponse(
        generate(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=report.csv"},
    )


# --- Server-Sent Events (SSE) ---


class SSEWithJSONErrors(EventSourceResponse):
    # FastAPI sets text/event-stream for SSE, but extra responses copy media_type. Set None to keep JSON errors.
    media_type = None


class Progress(BaseModel):
    percent: int
    message: str


LastEventId = Annotated[int, Field(ge=0, le=10)] | Literal["final"] | None


async def sse_resume(response: Response, last_event_id: Annotated[LastEventId, Header()] = None) -> LastEventId:
    if last_event_id == "final":
        response.status_code = 204
    return last_event_id


type LastEventIdDep = Annotated[LastEventId, Depends(sse_resume)]


@stream_api.get(
    "/sse",
    response_class=SSEWithJSONErrors,
    responses={204: {"description": "Stream completed"}},
)
async def sse_progress(last_event_id: LastEventIdDep) -> AsyncIterable[ServerSentEvent]:
    if last_event_id == "final":
        return
    start = last_event_id + 1 if last_event_id is not None else 1
    yield ServerSentEvent(comment="progress stream starts")
    for i in range(start, 11):
        await asyncio.sleep(0.3)
        yield ServerSentEvent(
            data=Progress(percent=i * 10, message=f"Processing step {i}/10"),
            event="progress",
            id=str(i),
        )
    yield ServerSentEvent(data=Progress(percent=100, message="Done"), event="done", id="final")
