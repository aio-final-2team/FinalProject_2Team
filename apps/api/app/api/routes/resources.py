"""알림·알림장·자료 API."""

from datetime import date as Date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Path, Query, Response, UploadFile
from pydantic import StringConstraints

from app.api.schemas.actions import NoteDraftIn, NoteBatchIn, NotePatchIn, NoteCorrectIn, MemoryConfirmIn, ChildAllergiesIn, SavedAnswerStatusIn, DocumentPatchIn, ConflictChoiceIn, ReadingLineIn
from app.api.schemas.actions import NoteCloseIn, NoteRevisionIn, NoteRevisionResponse
from app.api.schemas.auth import ChildList
from app.api.schemas.views import (NotificationList, NotificationResponse, DraftResponse, NoteList, NoteResponse,
                                  SendResponse, DocumentResponse, DocumentDetailResponse, DocumentList,
                                  MemoryKind, MemoryList, RegenerateResponse, MemoryConfirmation, ChildAllergiesResponse,
                                  SavedAnswerResponse, MealDays, MenuAnswers, MenuConfirmation, MenuReviewResponse, ReadingReviewResponse)
from app.api.schemas.base import NulFreeString
from app.api.schemas.common import errors
from app.core.auth import CurrentUser, current_user as note_user, require_roles as note_roles
from app.core.access_log import viewed
from app.core import config
from app.core.constants import DOCUMENT_SIZE_MESSAGE, MAX_DISPLAY_TITLE, MAX_DOCUMENT_BYTES
from app.core.errors import ApiError
from app.core.features import optional_feature
from app.core.note_activities import ActivitySuggestIn, ActivitySuggestions
from app import backend

# 자료 쓰기·상세도 DB 모드에서 연결했어요(T20). 두 모드 모두 역할만 확인하고 backend.documents를 그때그때 불러요.
require_roles = note_roles

router = APIRouter(tags=["알림장·자료"])
Sort = Literal["-created_at", "created_at"]
TypedTitle = Annotated[NulFreeString, StringConstraints(strip_whitespace=True, max_length=MAX_DISPLAY_TITLE)]


@router.get("/notifications", response_model=NotificationList, responses=errors(401, 422))
def notification_list(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100), sort: Sort = "-created_at",
                       user: CurrentUser = Depends(note_user)):
    return backend.notifications.listing(user, page, size, sort)


@router.post("/notifications/{notification_id}/read", response_model=NotificationResponse, responses=errors(401, 404, 422))
def notification_read(notification_id: int, user: CurrentUser = Depends(note_user)):
    return {"notification": backend.notifications.read(user, notification_id)}


@router.get("/classrooms/{classroom_id}/children", response_model=ChildList, responses=errors(401, 403, 404, 422))
def classroom_children(classroom_id: UUID, user: CurrentUser = Depends(note_roles("teacher", "director"))):
    return backend.notes.classroom_children(user, classroom_id, care=True)


@router.post("/classrooms/{classroom_id}/note-activities/suggest", response_model=ActivitySuggestions,
             responses=errors(401, 403, 404, 422, 503), dependencies=[Depends(optional_feature)])
def suggest_activities(classroom_id: UUID, body: ActivitySuggestIn,
                       user: CurrentUser = Depends(note_roles("teacher", "director"))):
    return backend.notes.suggest_activities(user, classroom_id, body)


@router.post("/daily-notes/drafts", status_code=202, response_model=DraftResponse,
             responses={200: {"model": DraftResponse}, **errors(401, 403, 404, 422)})
def draft_notes(body: NoteDraftIn, response: Response, background_tasks: BackgroundTasks,
                user: CurrentUser = Depends(note_roles("teacher"))):
    result, created = backend.notes.draft(user, body, background_tasks)
    if not created:
        response.status_code = 200
    return result


def closing_teacher(user: CurrentUser = Depends(note_roles("teacher"))):
    # mock에는 마감·정정 저장소가 없다. 실제 DB 창구만 연다.
    if config.settings.data_backend != "db":
        raise ApiError(404, "NOT_FOUND")
    return user


@router.post("/daily-notes/close", status_code=202, response_model=DraftResponse,
             responses={200: {"model": DraftResponse}, **errors(401, 403, 404, 409, 422)},
             description="A 전용 빈 마감 신호. child_id를 생략하면 반 전체를 마감하며 같은 신호는 200으로 답해요.")
def close_notes(body: NoteCloseIn, response: Response, background_tasks: BackgroundTasks,
                user: CurrentUser = Depends(closing_teacher)):
    result, created = backend.notes.draft(user, body, background_tasks, closing=True, child_id=body.child_id)
    if not created:
        response.status_code = 200
    return result


@router.post("/daily-notes/revisions", status_code=202, response_model=DraftResponse,
             responses={200: {"model": DraftResponse}, **errors(401, 403, 404, 409, 422)},
             description="A 전용 활동 접수. 이미 발송한 날이면 비공개 정정 후보만 만들며 발송본은 바꾸지 않아요.")
def propose_note_revision(body: NoteRevisionIn, response: Response, background_tasks: BackgroundTasks,
                          user: CurrentUser = Depends(closing_teacher)):
    result, created = backend.notes.draft(user, body, background_tasks, closing=True, child_id=body.child_id)
    if not created:
        response.status_code = 200
    return result


@router.get("/daily-notes/revisions/{review_id}", response_model=NoteRevisionResponse,
            responses=errors(401, 403, 404, 422),
            description="담당 교사만 최신 근거로 정정 후보를 읽어요. 설정을 끈 뒤에도 기존 후보는 조회할 수 있어요.")
def note_revision(review_id: UUID, user: CurrentUser = Depends(closing_teacher)):
    return backend.notes.revision(user, review_id)


@router.get("/daily-notes/drafts/{input_id}", response_model=DraftResponse, responses=errors(401, 403, 404, 422))
def draft_status(input_id: UUID, user: CurrentUser = Depends(note_roles("teacher"))):
    return backend.notes.draft_view(backend.notes.input_in_scope(user, input_id))


@router.post("/daily-notes/drafts/{input_id}/regenerate", status_code=202, response_model=RegenerateResponse,
             responses=errors(401, 403, 404, 409, 422))
def regenerate_notes(input_id: UUID, background_tasks: BackgroundTasks,
                     user: CurrentUser = Depends(note_roles("teacher"))):
    return backend.notes.regenerate(user, input_id, background_tasks)


@router.get("/memories", response_model=MemoryList, responses=errors(401, 403, 422))
def memory_list(kind: MemoryKind | None = None, page: int = Query(1, ge=1),
                size: int = Query(20, ge=1, le=100), sort: Sort = "-created_at",
                user: CurrentUser = Depends(note_user)):
    return backend.memories.list_memories(user, kind, page, size, sort)


@router.delete("/memories/{memory_id}", status_code=204, responses=errors(401, 403, 404, 422))
def delete_memory(memory_id: int = Path(..., ge=1), user: CurrentUser = Depends(note_user)):
    backend.memories.delete(user, memory_id)
    return Response(status_code=204)


@router.post("/memories/{memory_id}/confirm", response_model=MemoryConfirmation, responses=errors(401, 403, 404, 409, 422))
def confirm_memory(body: MemoryConfirmIn, background_tasks: BackgroundTasks, memory_id: int = Path(..., ge=1),
                   user: CurrentUser = Depends(note_roles("parent"))):
    result = backend.memories.confirm(user, memory_id, body.decision)
    if body.decision == "remember" and hasattr(backend.documents, "prepare_questions"):
        from app.core.jobs import isolated_step
        background_tasks.add_task(isolated_step, "menu_questions", lambda: backend.documents.prepare_questions(user.org_id))
    return result


@router.put("/children/{child_id}/allergies", response_model=ChildAllergiesResponse,
            responses=errors(401, 403, 404, 409, 422),
            summary="보호자가 아이의 등록된 알레르기를 직접 확인·수정해요")
def save_child_allergies(child_id: UUID, body: ChildAllergiesIn, background_tasks: BackgroundTasks,
                         user: CurrentUser = Depends(note_roles("parent"))):
    result = backend.memories.save_allergies(
        user, child_id, body.items,
        clear_all=body.clear_all, base_ids=body.base_ids, remove_note_ids=body.remove_note_ids,
    )
    if hasattr(backend.documents, "prepare_questions"):
        from app.core.jobs import isolated_step
        background_tasks.add_task(isolated_step, "menu_questions", lambda: backend.documents.prepare_questions(user.org_id))
    return result


@router.patch("/saved-answers/{answer_id}", response_model=SavedAnswerResponse, responses=errors(401, 403, 404, 409, 422))
def saved_answer_status(answer_id: UUID, body: SavedAnswerStatusIn,
                        user: CurrentUser = Depends(note_roles("teacher", "director"))):
    return backend.memories.set_saved_status(user, answer_id, body.status)


@router.get("/daily-notes", response_model=NoteList, responses=errors(401, 403, 404, 422))
def note_list(date: Date, classroom_id: UUID | None = None, page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
              sort: Sort = "-created_at", days: int = Query(1, ge=1, le=31,
                  description="date를 마지막 날로 포함하는 기간(최대 31일). 생략하면 기존 하루 조회"),
              user: CurrentUser = Depends(note_user)):
    return viewed("daily_note", backend.notes.list_notes(user, date, classroom_id, page, size, sort, days=days))


@router.patch("/daily-notes/{note_id}", response_model=NoteResponse, responses=errors(401, 403, 404, 409, 422))
def patch_note(note_id: UUID, body: NotePatchIn, user: CurrentUser = Depends(note_roles("teacher"))):
    return backend.notes.patch(user, note_id, body)


@router.post("/daily-notes/{note_id}/correct", response_model=NoteResponse,
             responses=errors(401, 403, 404, 409, 422),
             description="[제안] 보낸 알림장만 정정하고 보호자에게 알림을 남겨요. 현재 version이 필요해요.")
def correct_note(note_id: UUID, body: NoteCorrectIn, user: CurrentUser = Depends(note_roles("teacher", "director"))):
    return backend.notes.correct(user, note_id, body)


@router.post("/daily-notes/send", response_model=SendResponse, responses=errors(401, 403, 404, 409, 422),
             description="초안 작업이 queued·running·failed면 409 NOTE_BATCH_BLOCKED, details.blocked=[]로 답해요.")
def send_notes(body: NoteBatchIn, user: CurrentUser = Depends(note_roles("teacher"))):
    return backend.notes.send(user, body)


def _document(user, row, **options):
    """자료 응답 하나. 식단·일정을 어디까지 확인했는지와 다른 자료와 다르게 적힌 곳도 같이 보내요."""
    document = {**backend.documents.view(row, **options), "menu_review": backend.documents.menu_review(user, row),
                "event_review": backend.documents.event_review(user, row),
                **backend.documents.comparison(user, row)}
    if user.role != "parent":
        review = document.get("event_review") or {}
        hidden = {*review.get("unread_pages", []), *review.get("partial_pages", [])}
        document["reading_review"] = None
        if config.settings.data_backend == "db":  # 가짜 저장소로 켤 때는 DB 모듈을 불러오지 않아요
            from app.modules.documents import reading_review
            document["reading_review"] = reading_review.view(user, row, hidden=hidden)
    return {**document, "open_conflicts": sum(c.get("choice", "old") is None for c in document["conflicts"])}


@router.post("/documents", status_code=202, response_model=DocumentResponse,
             responses={200: {"model": DocumentResponse}, **errors(401, 403, 404, 409, 413, 422)},
             description="적재 실패는 202 응답의 error로 알리고 자료 행은 지워요. 실패한 ID의 상세 조회는 404예요.")
def upload_document(response: Response, background_tasks: BackgroundTasks, file: UploadFile = File(...),
                    doc_type: Literal["notice", "schedule", "menu", "policy", "consult_timetable", "law", "public_data"] = Form(...),
                    visibility: Literal["staff", "parents", "all"] = Form(...), effective_from: Date = Form(...),
                    classroom_ids: list[UUID] = Form([], alias="classroom_ids[]"),
                    classroom_ids_plain: list[UUID] = Form([], alias="classroom_ids"),
                    replaces_document_id: UUID | None = Form(None),
                    display_title: TypedTitle | None = Form(None),
                    user: CurrentUser = Depends(require_roles("teacher", "director"))):
    data = file.file.read(MAX_DOCUMENT_BYTES + 1)
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ApiError(413, "VALIDATION_FAILED", message=DOCUMENT_SIZE_MESSAGE)
    # 반 범위는 classroom_ids[]·classroom_ids 어느 이름으로 와도 받는다. 이름이 달라 빈 목록(=원 전체)으로 저장되던 것을 막는다
    doc, created = backend.documents.upload(user, file.filename or "자료", data, doc_type, visibility,
                                    [*classroom_ids, *classroom_ids_plain], effective_from, replaces_document_id,
                                    display_title=display_title)
    if not created:
        response.status_code = 200
    document = _document(user, doc)
    if created:
        from app.core.jobs import dispatch
        for find in (backend.documents.menu_job, backend.documents.event_job, backend.documents.compare_job):
            if job := find(user.org_id, document["id"]):
                dispatch("agent_dispatch", job, background_tasks)
    if document["ingest_status"] == "failed":
        backend.documents.discard_failed(user, document["id"])
    return {"document": document}


@router.get("/documents", response_model=DocumentList, responses=errors(401, 403, 422))
def document_list(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100), sort: Sort = "-created_at",
                  user: CurrentUser = Depends(note_roles("teacher", "director", "parent"))):
    # 학부모는 상세와 같은 범위(사용 중인 보호자용 자료 중 원 전체·아이 반 것)에서 통신문·식단표만 받아요.
    listing = backend.documents.list_documents(user, page, size, sort)
    if user.role == "parent":
        listing = {**listing, "items": [{**item, "conflicts": [], "error": None} for item in listing["items"]]}
    return listing


@router.get("/documents/{document_id}", response_model=DocumentDetailResponse, responses=errors(401, 403, 404, 422))
def document_detail(document_id: UUID, user: CurrentUser = Depends(require_roles("teacher", "director", "parent"))):
    # 학부모는 원 일정의 출처 통신문을 열 때 와요. 보호자용 사용 중 자료 중 원 전체·아이 반 것만 봐요(in_scope).
    row = backend.documents.in_scope(user, document_id)
    document = _document(user, row, include_chunks=True, parent=user.role == "parent")
    if user.role == "parent":
        # 충돌 목록은 올릴 때 원의 모든 자료와 견준 것이라 교직원 전용 자료의 제목·값·위치가 들어 있을 수 있어요.
        # 적재 오류도 교직원이 다시 올릴 때 보는 칸이에요. 학부모에게는 칸 모양만 두고 비워요.
        document = {**document, "conflicts": [], "error": None}
    document["withdraw"] = backend.documents.withdraw_info(user, row)
    return {"document": document}


@router.delete("/documents/{document_id}", status_code=204, responses=errors(401, 403, 404, 422),
               summary="올린 자료와 그 자료만의 일정 내리기")
def withdraw_document(document_id: UUID, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    backend.documents.withdraw(user, document_id)
    return Response(status_code=204)


@router.patch("/documents/{document_id}", response_model=DocumentResponse, responses=errors(401, 403, 404, 409, 422),
              description="모든 화면에 보일 공통 제목을 고쳐요. 파일 이름(title)은 그대로예요. 담임은 자기 반 자료만, 원 전체 자료는 원장만 해요.")
def rename_document(document_id: UUID, body: DocumentPatchIn,
                    user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return {"document": _document(user, backend.documents.rename(user, document_id, body.display_title))}


@router.post("/documents/{document_id}/conflicts/{check_id}", response_model=DocumentResponse,
             responses=errors(401, 403, 404, 409, 422), summary="다르게 적힌 곳에서 맞는 쪽 고르기",
             description="new는 나중에 올린 자료, old는 먼저 올린 자료, both는 서로 다른 행사라 둘 다 맞다는 뜻이에요. "
                         "두 자료가 모두 반 자료고 쉬는 날 이야기가 아니면 겹치는 반 담임도 골라요. 이미 골랐거나 자료가 바뀌었으면 409예요.")
def choose_conflict(document_id: UUID, check_id: UUID, body: ConflictChoiceIn,
                    user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return {"document": _document(user, backend.documents.choose_conflict(user, document_id, check_id, body.choice))}


@router.post("/documents/{document_id}/comparison", status_code=202, response_model=DocumentResponse,
             responses=errors(401, 403, 404, 409, 422), summary="맞춰 보지 못한 자료 다시 맞춰 보기")
def compare_again(document_id: UUID, background_tasks: BackgroundTasks,
                  user: CurrentUser = Depends(require_roles("teacher", "director"))):
    from app.core.jobs import dispatch

    row, job = backend.documents.compare_again(user, document_id)
    document = _document(user, row)
    dispatch("agent_dispatch", job, background_tasks)
    return {"document": document}


@router.get("/meals", response_model=MealDays, response_model_exclude_unset=True, responses=errors(401, 403, 404, 422), summary="기간별 식단과 확인할 끼니")
def meals(date_from: Date = Query(alias="from"), date_to: Date = Query(alias="to"),
          child_id: UUID | None = None, classroom_id: UUID | None = None,
          user: CurrentUser = Depends(require_roles("teacher", "director", "parent"))):
    return backend.documents.meals(user, date_from, date_to, child_id, classroom_id)


@router.put("/documents/{document_id}/menu", response_model=MenuReviewResponse,
            responses=errors(401, 403, 404, 409, 422), summary="식단 원문 대조와 확인")
def confirm_menu(document_id: UUID, body: MenuConfirmation, background_tasks: BackgroundTasks,
                 user: CurrentUser = Depends(require_roles("teacher", "director"))):
    review = backend.documents.confirm_menu(user, document_id, body)
    if review["questions"] is None:  # 고친 음식 이름을 새로 읽어야 하면 다음 점검을 기다리지 않고 바로 준비해요
        from app.core.jobs import isolated_step
        background_tasks.add_task(isolated_step, "menu_questions", lambda: backend.documents.prepare_questions(user.org_id))
    return {"menu_review": review}


@router.put("/documents/{document_id}/menu/allergies", response_model=MenuReviewResponse,
            responses=errors(401, 403, 404, 409, 422), summary="식단 번호로 가릴 수 없는 알레르기 물음에 답하기")
def answer_menu(document_id: UUID, body: MenuAnswers,
                user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return {"menu_review": backend.documents.answer_menu(user, document_id, body)}


@router.get("/documents/{document_id}/reading/{line_id}/image", response_class=Response,
            responses=errors(401, 403, 404, 409, 422), summary="옮긴 글의 가린 그림 조각")
def reading_image(document_id: UUID, line_id: int = Path(ge=0), user: CurrentUser = Depends(require_roles("teacher", "director"))):
    if config.settings.data_backend != "db":
        raise ApiError(404, "NOT_FOUND")
    from app.modules.documents import reading_review
    return Response(reading_review.image(user, document_id, line_id), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.post("/documents/{document_id}/reading/{line_id}", response_model=ReadingReviewResponse,
             responses=errors(401, 403, 404, 409, 422), summary="옮긴 글 한 줄 확인·고치기")
def reading_decide(document_id: UUID, body: ReadingLineIn, background_tasks: BackgroundTasks,
                   line_id: int = Path(ge=0), user: CurrentUser = Depends(require_roles("teacher", "director"))):
    from app.core.jobs import dispatch
    if config.settings.data_backend != "db":
        raise ApiError(404, "NOT_FOUND")
    from app.modules.documents import reading_review
    review, jobs = reading_review.decide(user, document_id, line_id, body.text)
    for job in jobs:
        dispatch("agent_dispatch", job, background_tasks)
    return {"reading_review": review}
