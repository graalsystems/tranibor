# SPDX-License-Identifier: Apache-2.0
"""What an extension asks the people of a customer (S112-67): `listMyAppQuestions` and `answerMyAppQuestion`.
Without an extension the list is empty and every answer is a 404."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict

from ...app_sessions import AppCtx
from ...deps import Db
from ...services.apps import questions

router = APIRouter(tags=["apps"])


class AppQuestionDto(BaseModel):
    id: str
    title: str
    text: str
    yes: str
    no: str
    asked_at: datetime
    expires_at: datetime | None = None


class AppQuestionList(BaseModel):
    items: list[AppQuestionDto]


class AppQuestionAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: Literal["yes", "no"]


@router.get(
    "/me/apps/{org}/{app}/questions", response_model=AppQuestionList, operation_id="listMyAppQuestions"
)
async def list_my_app_questions(ctx: AppCtx, session: Db) -> AppQuestionList:
    return AppQuestionList(items=[AppQuestionDto(**q) for q in await questions.listed(session, ctx)])


@router.post(
    "/me/apps/{org}/{app}/questions/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="answerMyAppQuestion",
)
async def answer_my_app_question(id: str, body: AppQuestionAnswer, ctx: AppCtx, session: Db) -> Response:
    await questions.answer(session, ctx, id, body.choice)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
