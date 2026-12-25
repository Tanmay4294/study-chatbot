import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import get_db
from app.deps import csrf_guard, current_user
from app.routers.packs import owned as owned_pack
from app.study import Difficulty, generate, grade, next_review

router = APIRouter(dependencies=[Depends(csrf_guard)])


class QuizRequest(BaseModel):
    pack_id: UUID
    count: Literal[10, 20, 50] = 10
    difficulty: Difficulty = "medium"


class Start(BaseModel):
    minutes: int = Field(default=30, ge=1, le=240)


class Answer(BaseModel):
    question_id: UUID
    response: str = Field(max_length=10000)


class Submission(BaseModel):
    submission_id: UUID
    answers: list[Answer] = Field(max_length=50)


class Review(BaseModel):
    submission_id: UUID
    rating: Literal["difficult", "medium", "easy"]


def clock():
    return datetime.now(timezone.utc)


def query(db, sql, **args):
    return db.execute(text(sql), args)


def owner_row(db, table, id, owner, lock=False):
    row = (
        query(
            db,
            f"select * from {table} where id=:id and owner_id=:owner"
            + (" for update" if lock else ""),
            id=id,
            owner=owner,
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Resource unavailable")
    return row


@router.post("/quizzes", status_code=201)
def create_quiz(body: QuizRequest, user=Depends(current_user), db=Depends(get_db)):
    pack = owned_pack(db, user.id, body.pack_id)
    if pack.status != "ready":
        raise HTTPException(409, "Pack is not ready")
    snapshot = pack.source_snapshot
    try:
        questions = generate(snapshot, body.count, body.difficulty)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            502, "Question generation failed. Check the provider configuration."
        ) from exc
    if not questions:
        raise HTTPException(422, "No usable questions could be generated from this pack. Try more source material or regenerate.")
    shortfall = (
        f"The material supports {len(questions)} distinct questions, not {body.count}."
        if len(questions) < body.count
        else None
    )
    quiz = query(
        db,
        "insert into quizzes(owner_id,pack_id,title,requested_count,shortfall) values(:o,:p,:title,:count,:shortfall) returning id",
        o=user.id,
        p=body.pack_id,
        title=pack.title,
        count=body.count,
        shortfall=shortfall,
    ).scalar_one()
    sources = {UUID(u["id"]): u for u in snapshot}
    for q in questions:
        excerpts = [
            {
                "chunk_id": str(cid),
                "title": sources[cid]["document_title"],
                "location": sources[cid]["location"],
                "text": sources[cid]["text"],
            }
            for cid in q.chunk_ids
        ]
        query(
            db,
            """insert into questions(owner_id,quiz_id,kind,difficulty,topic,prompt,options,answer_key,rubric,chunk_ids,excerpts)
            values(:o,:quiz,:kind,:difficulty,:topic,:prompt,cast(:options as jsonb),cast(:key as jsonb),cast(:rubric as jsonb),:ids,cast(:excerpts as jsonb))""",
            o=user.id,
            quiz=quiz,
            kind=q.kind,
            difficulty=q.difficulty,
            topic=q.topic,
            prompt=q.prompt,
            options=json.dumps(q.options),
            key=json.dumps({"answer": q.answer, "accepted": q.accepted}),
            rubric=json.dumps(q.rubric),
            ids=q.chunk_ids,
            excerpts=json.dumps(excerpts),
        )
    db.commit()
    return {"id": quiz, "count": len(questions), "shortfall": shortfall}


@router.get("/quizzes")
def list_quizzes(user=Depends(current_user), db=Depends(get_db)):
    return (
        query(
            db,
            """select q.id,q.title,q.pack_id,q.requested_count,q.shortfall,q.created_at,count(questions.id) as count
        from quizzes q left join questions on questions.quiz_id=q.id and questions.owner_id=q.owner_id
        where q.owner_id=:o group by q.id order by q.created_at desc""",
            o=user.id,
        )
        .mappings()
        .all()
    )


@router.get("/questions/{id}")
def question(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    row = (
        query(
            db,
            "select id,kind,difficulty,topic,prompt,options,marks from questions where id=:id and owner_id=:o",
            id=id,
            o=user.id,
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Resource unavailable")
    return row


@router.post("/quizzes/{id}/start", status_code=201)
def start(id: UUID, body: Start, user=Depends(current_user), db=Depends(get_db)):
    owner_row(db, "quizzes", id, user.id)
    questions = (
        query(
            db,
            "select id,kind,difficulty,topic,prompt,options,marks from questions where owner_id=:o and quiz_id=:id order by id",
            o=user.id,
            id=id,
        )
        .mappings()
        .all()
    )
    if not questions:
        raise HTTPException(409, "Quiz has no questions")
    now = clock()
    row = (
        query(
            db,
            "insert into attempts(owner_id,quiz_id,started_at,deadline_at) values(:o,:q,:now,:deadline) returning id,deadline_at",
            o=user.id,
            q=id,
            now=now,
            deadline=now + timedelta(minutes=body.minutes),
        )
        .mappings()
        .one()
    )
    db.commit()
    return {
        "attempt_id": row.id,
        "deadline_at": row.deadline_at,
        "questions": questions,
    }


def result(db, attempt):
    answers = (
        query(
            db,
            """select aa.question_id,aa.response,aa.correct,aa.feedback,q.prompt,q.topic,q.kind,q.options,q.excerpts
        from attempt_answers aa join questions q on q.id=aa.question_id and q.quiz_id=aa.quiz_id
        where aa.attempt_id=:id order by q.id""",
            id=attempt.id,
        )
        .mappings()
        .all()
    )
    return {
        "attempt_id": attempt.id,
        "score": attempt.score,
        "total": len(answers),
        "submitted_at": attempt.submitted_at,
        "answers": answers,
    }


@router.post("/attempts/{id}/submit")
def submit(id: UUID, body: Submission, user=Depends(current_user), db=Depends(get_db)):
    attempt = owner_row(db, "attempts", id, user.id, True)
    if attempt.submitted_at:
        if attempt.submission_id != body.submission_id:
            raise HTTPException(409, "Attempt already submitted")
        return result(db, attempt)
    if clock() > attempt.deadline_at + timedelta(seconds=10):
        raise HTTPException(409, "Deadline passed")
    questions = (
        query(
            db,
            "select * from questions where owner_id=:o and quiz_id=:q order by id",
            o=user.id,
            q=attempt.quiz_id,
        )
        .mappings()
        .all()
    )
    answers = {a.question_id: a.response for a in body.answers}
    if len(answers) != len(body.answers) or not set(answers) <= set(
        q.id for q in questions
    ):
        raise HTTPException(422, "Invalid or duplicate question ID")
    try:
        existing = query(
            db, "select id from attempts where submission_id=:s", s=body.submission_id
        ).first()
        if existing:
            raise HTTPException(409, "Submission ID already used")
        total = 0
        for q in questions:
            response = answers.get(q.id, "")
            correct, feedback = grade(q, response)
            if q.kind == "mcq":
                feedback["answer"] = q.options[int(q.answer_key["answer"])]
            total += int(correct)
            query(
                db,
                """insert into attempt_answers(attempt_id,quiz_id,question_id,response,correct,feedback)
                values(:id,:quiz,:question,:response,:correct,cast(:feedback as jsonb))""",
                id=id,
                quiz=attempt.quiz_id,
                question=q.id,
                response=response,
                correct=correct,
                feedback=json.dumps(feedback),
            )
        query(
            db,
            "update attempts set submitted_at=:now,score=:score,submission_id=:submission where id=:id and owner_id=:o",
            now=clock(),
            score=total,
            submission=body.submission_id,
            id=id,
            o=user.id,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Submission ID already used")
    return result(db, owner_row(db, "attempts", id, user.id))


@router.get("/attempts")
def attempts(user=Depends(current_user), db=Depends(get_db)):
    return (
        query(
            db,
            """select a.id,a.started_at,a.deadline_at,a.submitted_at,a.score,q.title,
        (select count(*) from questions where quiz_id=a.quiz_id) as total
        from attempts a join quizzes q on q.id=a.quiz_id and q.owner_id=a.owner_id where a.owner_id=:o order by a.started_at desc""",
            o=user.id,
        )
        .mappings()
        .all()
    )


@router.get("/attempts/{id}")
def attempt_result(id: UUID, user=Depends(current_user), db=Depends(get_db)):
    attempt = owner_row(db, "attempts", id, user.id)
    if not attempt.submitted_at:
        questions = (
            query(
                db,
                "select id,kind,difficulty,topic,prompt,options,marks from questions where owner_id=:o and quiz_id=:id order by id",
                o=user.id,
                id=attempt.quiz_id,
            )
            .mappings()
            .all()
        )
        return {
            "attempt_id": attempt.id,
            "deadline_at": attempt.deadline_at,
            "questions": questions,
        }
    return result(db, attempt)


@router.get("/cards/due")
def due_cards(user=Depends(current_user), db=Depends(get_db)):
    return (
        query(
            db,
            """select f.id,f.question,f.answer,f.difficulty,f.pack_id,coalesce(s.due_at,now()) as due_at,f.excerpts
        from flashcards f join packs p on p.id=f.pack_id and p.owner_id=f.owner_id
        left join card_state s on s.card_id=f.id and s.owner_id=f.owner_id
        where f.owner_id=:o and p.status='ready' and coalesce(s.due_at,now())<=now()
        order by coalesce(s.due_at,now()),f.id""",
            o=user.id,
        )
        .mappings()
        .all()
    )


@router.post("/cards/{id}/review")
def review(id: UUID, body: Review, user=Depends(current_user), db=Depends(get_db)):
    owner_row(db, "flashcards", id, user.id, True)
    existing = (
        query(
            db,
            "select * from review_events where submission_id=:s",
            s=body.submission_id,
        )
        .mappings()
        .first()
    )
    if existing:
        if (
            existing.owner_id != user.id
            or existing.card_id != id
            or existing.rating != body.rating
        ):
            raise HTTPException(409, "Submission ID already used")
        return {"due_at": existing.due_at, "rating": existing.rating}
    state = (
        query(
            db,
            "select * from card_state where card_id=:id and owner_id=:o",
            id=id,
            o=user.id,
        )
        .mappings()
        .first()
    )
    now = clock()
    due, days = next_review(now, body.rating, state.interval_days if state else 0)
    try:
        query(
            db,
            """insert into card_state(card_id,owner_id,due_at,interval_days,last_rating) values(:id,:o,:due,:days,:rating)
            on conflict(card_id) do update set due_at=excluded.due_at,interval_days=excluded.interval_days,last_rating=excluded.last_rating""",
            id=id,
            o=user.id,
            due=due,
            days=days,
            rating=body.rating,
        )
        query(
            db,
            "insert into review_events(submission_id,card_id,owner_id,rating,reviewed_at,due_at) values(:s,:id,:o,:rating,:now,:due)",
            s=body.submission_id,
            id=id,
            o=user.id,
            rating=body.rating,
            now=now,
            due=due,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Submission ID already used")
    return {"due_at": due, "rating": body.rating}


@router.get("/analytics")
def analytics(user=Depends(current_user), db=Depends(get_db)):
    topics = (
        query(
            db,
            """select q.topic,count(*) as answered,avg(aa.correct::int) as accuracy,max(a.submitted_at) as last_seen
        from attempt_answers aa join attempts a on a.id=aa.attempt_id and a.owner_id=:o
        join questions q on q.id=aa.question_id and q.owner_id=a.owner_id group by q.topic order by accuracy,q.topic""",
            o=user.id,
        )
        .mappings()
        .all()
    )
    sources = (
        query(
            db,
            """select distinct q.topic,q.excerpts from questions q join attempt_answers aa on aa.question_id=q.id
        join attempts a on a.id=aa.attempt_id and a.owner_id=q.owner_id where q.owner_id=:o""",
            o=user.id,
        )
        .mappings()
        .all()
    )
    enriched = []
    for row in topics:
        refs = {
            s["chunk_id"]: s
            for r in sources
            if r.topic == row.topic
            for s in r.excerpts
        }
        enriched.append(
            dict(row)
            | {
                "accuracy": float(row.accuracy),
                "weak": row.answered >= 3 and row.accuracy < 0.6,
                "sources": list(refs.values()),
            }
        )
    return {
        "topics": enriched,
        "attempts": attempts(user=user, db=db),
        "cards_due": len(due_cards(user=user, db=db)),
        "reviews": query(
            db,
            "select card_id,rating,reviewed_at,due_at from review_events where owner_id=:o order by reviewed_at desc limit 50",
            o=user.id,
        )
        .mappings()
        .all(),
    }
