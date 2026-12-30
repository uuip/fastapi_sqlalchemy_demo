import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body
from pydantic import BaseModel

from app.schemas.response import DEFAULT_RESPONSES

logger = logging.getLogger(__name__)

bg_api = APIRouter(prefix="/bg", tags=["Background Tasks"], responses=DEFAULT_RESPONSES)


async def simulate_send_email(email: str, message: str):
    await asyncio.sleep(2)
    logger.info("Email sent to %s: %s", email, message)


type Email = Annotated[
    str,
    Body(embed=True, min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$"),
]


class EmailScheduled(BaseModel):
    message: str


@bg_api.post("/send-email")
async def send_email_bg(email: Email, background_tasks: BackgroundTasks) -> EmailScheduled:
    background_tasks.add_task(simulate_send_email, email, "Welcome!")
    return EmailScheduled(message="Email task scheduled")
