import json as _json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.auth.dependencies import require_roles, get_current_user
from app.database import get_db
from app.models import (
    User, Assessment, AssessmentQuestion, AssessmentAttempt,
    AssessmentAssignment, AssessmentViolation, AssessmentSavedAnswers,
    CandidateProfile, CandidateSkill, Apprenticeship, Skill, Application,
)
from app.schemas import (
    AssessmentCreate, AssessmentSubmit, AssessmentAssign,
    AssessmentStart, AssessmentSaveAnswers,
    AssessmentViolationReport, AssessmentReview,
    GrantSecondRoundRequest, SetEligibilityVerdictRequest,
)
from datetime import datetime

router = APIRouter(prefix="/assessments", tags=["Assessments"])


def _employer_can_act_on_assessment(user, a, db):
    """Returns True if user is allowed to act on assessment `a`."""
    if user.role != "employer":
        return True  # admin always allowed
    if a.created_by == user.id:
        return True
    if a.listing_id:
        listing = db.query(Apprenticeship).filter(
            Apprenticeship.id == a.listing_id,
            Apprenticeship.employer_id == user.id,
        ).first()
        return listing is not None
    return False


ALLOWED_DIFFICULTIES = {"easy", "medium", "hard"}
ALLOWED_Q_TYPES      = {"mcq", "short", "theory"}
MAX_VIOLATIONS       = 3   # auto-submit on 3rd violation


def level_for(score):
    if score >= 85: return "advanced"
    if score >= 70: return "intermediate"
    if score >= 50: return "beginner"
    return "not_verified"


def _attempt_count(assessment_id: int, candidate_id: int, db: Session) -> int:
    return db.query(AssessmentAttempt).filter_by(
        assessment_id=assessment_id, candidate_id=candidate_id
    ).count()


def _max_allowed(a: Assessment, candidate_id: int, db: Session) -> int:
    base = a.max_attempts
    # Extra attempts granted by employer for private assessments
    asgn = db.query(AssessmentAssignment).filter_by(
        assessment_id=a.id, candidate_id=candidate_id
    ).first()
    extra = asgn.extra_attempts if asgn else 0
    return base + extra


def _serialize_assessment(a: Assessment, db: Session, include_questions=False, include_correct=False):
    skill   = db.get(Skill, a.skill_id)
    creator = db.get(User, a.created_by)
    listing = db.get(Apprenticeship, a.listing_id) if a.listing_id else None
    out = {
        "id":               a.id,
        "skill_id":         a.skill_id,
        "skill_name":       skill.name if skill else "",
        "title":            a.title,
        "description":      a.description,
        "difficulty":       a.difficulty,
        "status":           a.status,
        "created_by":       a.created_by,
        "creator_name":     creator.name if creator else "",
        "creator_role":     creator.role if creator else "",
        "created_at":       a.created_at,
        "is_private":       a.is_private,
        "listing_id":       a.listing_id,
        "listing_title":    listing.title if listing else None,
        "duration_minutes": a.duration_minutes,
        "max_attempts":     a.max_attempts,
    }
    if include_questions:
        qs = db.query(AssessmentQuestion).filter_by(assessment_id=a.id).all()
        questions = []
        for q in qs:
            qd = {
                "id":            q.id,
                "question_type": q.question_type,
                "question":      q.question,
            }
            if q.question_type == "mcq":
                qd["options"] = {"A": q.option_a, "B": q.option_b, "C": q.option_c, "D": q.option_d}
                if include_correct:
                    qd["correct_option"] = q.correct_option
            else:
                if include_correct:
                    qd["model_answer"] = q.model_answer
            questions.append(qd)
        out["questions"]      = questions
        out["question_count"] = len(questions)
        out["mcq_count"]      = sum(1 for q in qs if q.question_type == "mcq")
        out["short_count"]    = sum(1 for q in qs if q.question_type == "short")
        out["theory_count"]   = sum(1 for q in qs if q.question_type == "theory")
    else:
        count = db.query(AssessmentQuestion).filter_by(assessment_id=a.id).count()
        out["question_count"] = count
    return out


# ── Create ───────────────────────────────────────────────────────────────────

@router.post("")
def create_assessment(
    data: AssessmentCreate,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    if data.difficulty not in ALLOWED_DIFFICULTIES:
        data.difficulty = "medium"
    if data.status not in {"draft", "approved"}:
        data.status = "approved"

    skill = db.get(Skill, data.skill_id)
    if not skill:
        raise HTTPException(404, f"Skill {data.skill_id} not found")

    if data.listing_id:
        listing = db.get(Apprenticeship, data.listing_id)
        if not listing:
            raise HTTPException(404, "Listing not found")
        if user.role == "employer" and listing.employer_id != user.id:
            raise HTTPException(403, "You can only attach assessments to your own listings")

    a = Assessment(
        skill_id         = data.skill_id,
        title            = data.title,
        description      = data.description,
        difficulty       = data.difficulty,
        status           = data.status,
        created_by       = user.id,
        is_private       = data.is_private,
        listing_id       = data.listing_id if data.is_private else None,
        duration_minutes = data.duration_minutes,
        max_attempts     = data.max_attempts,
    )
    db.add(a)
    db.flush()

    for q in data.questions:
        qtype = q.get("question_type", "mcq")
        if qtype not in ALLOWED_Q_TYPES:
            qtype = "mcq"
        db.add(AssessmentQuestion(
            assessment_id  = a.id,
            question_type  = qtype,
            question       = q.get("question", ""),
            option_a       = q.get("option_a") or q.get("option_A"),
            option_b       = q.get("option_b") or q.get("option_B"),
            option_c       = q.get("option_c") or q.get("option_C"),
            option_d       = q.get("option_d") or q.get("option_D"),
            correct_option = q.get("correct_option"),
            model_answer   = q.get("model_answer"),
        ))

    db.commit()
    db.refresh(a)
    return _serialize_assessment(a, db, include_questions=True, include_correct=True)


# ── List public assessments ──────────────────────────────────────────────────

@router.get("")
def list_assessments(db: Session = Depends(get_db)):
    rows = (
        db.query(Assessment)
        .filter(Assessment.status == "approved", Assessment.is_private == False)
        .order_by(Assessment.created_at.desc())
        .all()
    )
    return [_serialize_assessment(r, db, include_questions=False) for r in rows]


# ── Employer: list own assessments ───────────────────────────────────────────

@router.get("/employer/mine")
def employer_assessments(
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(Assessment)
        .filter(Assessment.created_by == user.id)
        .order_by(Assessment.created_at.desc())
        .all()
    )
    result = []
    for a in rows:
        serialized = _serialize_assessment(a, db, include_questions=True, include_correct=True)
        if a.is_private:
            assignments = db.query(AssessmentAssignment).filter_by(assessment_id=a.id).all()
            assigned_info = []
            for asgn in assignments:
                candidate = db.get(User, asgn.candidate_id)
                attempts = (
                    db.query(AssessmentAttempt)
                    .filter_by(assessment_id=a.id, candidate_id=asgn.candidate_id)
                    .order_by(AssessmentAttempt.completed_at.desc())
                    .all()
                )
                latest = attempts[0] if attempts else None
                # Gather violations for the latest attempt
                violations = []
                if latest:
                    vrows = db.query(AssessmentViolation).filter_by(attempt_id=latest.id).all()
                    violations = [{"type": v.violation_type, "level": v.violation_level, "at": v.recorded_at.isoformat()} for v in vrows]
                assigned_info.append({
                    "candidate_id":    asgn.candidate_id,
                    "candidate_name":  candidate.name if candidate else "Unknown",
                    "candidate_email": candidate.email if candidate else "",
                    "deadline":        asgn.deadline.isoformat() if asgn.deadline else None,
                    "assigned_at":     asgn.assigned_at.isoformat(),
                    "extra_attempts":  asgn.extra_attempts,
                    "attempts_used":   len(attempts),
                    "max_allowed":     _max_allowed(a, asgn.candidate_id, db),
                    "completed":       latest is not None,
                    "score":           latest.score if latest else None,
                    "level":           latest.level if latest else None,
                    "completed_at":    latest.completed_at.isoformat() if latest else None,
                    "time_taken_seconds": latest.time_taken_seconds if latest else None,
                    "violation_count": latest.violation_count if latest else 0,
                    "is_flagged":      latest.is_flagged if latest else False,
                    "flagged_reason":  latest.flagged_reason if latest else None,
                    "auto_submitted":  latest.auto_submitted if latest else False,
                    "employer_reviewed": latest.employer_reviewed if latest else False,
                    "employer_verdict":  latest.employer_verdict if latest else None,
                    "latest_attempt_id": latest.id if latest else None,
                    "violations":      violations,
                    "attempt_history": [
                        {
                            "attempt_id":   att.id,
                            "attempt_number": att.attempt_number,
                            "score":        att.score,
                            "level":        att.level,
                            "completed_at": att.completed_at.isoformat(),
                            "violation_count": att.violation_count,
                            "is_flagged":   att.is_flagged,
                            "auto_submitted": att.auto_submitted,
                            "employer_reviewed": att.employer_reviewed,
                            "employer_verdict":  att.employer_verdict,
                        }
                        for att in attempts
                    ],
                    # Second round / eligibility fields
                    "second_round_granted_at": asgn.second_round_granted_at.isoformat() if asgn.second_round_granted_at else None,
                    "second_round_assessment_id": asgn.second_round_assessment_id,
                    "second_round_notes":   asgn.second_round_notes,
                    "eligibility_verdict":  asgn.eligibility_verdict,
                    "eligibility_decided_at": asgn.eligibility_decided_at.isoformat() if asgn.eligibility_decided_at else None,
                })
            serialized["assigned_candidates"] = assigned_info
        result.append(serialized)
    return result


# ── Candidate: list assigned assessments ─────────────────────────────────────

@router.get("/assigned/me")
def my_assigned_assessments(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assignments = db.query(AssessmentAssignment).filter_by(candidate_id=user.id).all()
    result = []
    for asgn in assignments:
        a = db.get(Assessment, asgn.assessment_id)
        if not a or a.status != "approved":
            continue
        employer = db.get(User, a.created_by)
        listing  = db.get(Apprenticeship, a.listing_id) if a.listing_id else None
        attempts = (
            db.query(AssessmentAttempt)
            .filter_by(assessment_id=a.id, candidate_id=user.id)
            .order_by(AssessmentAttempt.attempt_number.asc())
            .all()
        )
        latest = attempts[-1] if attempts else None
        attempts_used = len(attempts)
        max_allowed = _max_allowed(a, user.id, db)

        # Load saved answers so candidate can resume
        saved = db.query(AssessmentSavedAnswers).filter_by(
            assessment_id=a.id, candidate_id=user.id
        ).first()

        result.append({
            "assessment_id":    a.id,
            "title":            a.title,
            "description":      a.description,
            "difficulty":       a.difficulty,
            "skill_id":         a.skill_id,
            "skill_name":       (db.get(Skill, a.skill_id).name if db.get(Skill, a.skill_id) else ""),
            "employer_name":    employer.name if employer else "",
            "listing_title":    listing.title if listing else None,
            "deadline":         asgn.deadline.isoformat() if asgn.deadline else None,
            "assigned_at":      asgn.assigned_at.isoformat(),
            "duration_minutes": a.duration_minutes,
            "max_attempts":     max_allowed,
            "attempts_used":    attempts_used,
            "attempts_remaining": max(0, max_allowed - attempts_used),
            "completed":        latest is not None,
            "score":            latest.score if latest else None,
            "level":            latest.level if latest else None,
            "completed_at":     latest.completed_at.isoformat() if latest else None,
            "is_flagged":       latest.is_flagged if latest else False,
            "question_count":   db.query(AssessmentQuestion).filter_by(assessment_id=a.id).count(),
            "saved_answers":    _json.loads(saved.answers_json) if saved else {},
            "attempt_history":  [
                {
                    "attempt_number": att.attempt_number,
                    "score":        att.score,
                    "level":        att.level,
                    "completed_at": att.completed_at.isoformat(),
                    "violation_count": att.violation_count,
                    "is_flagged":   att.is_flagged,
                }
                for att in attempts
            ],
        })
    return result


# ── Candidate: start an attempt ──────────────────────────────────────────────

@router.post("/{assessment_id}/start")
def start_attempt(
    assessment_id: int,
    _data: AssessmentStart,
    user: User = Depends(require_roles("candidate")),
    db: Session = Depends(get_db),
):
    """
    Called when the candidate confirms the start-instructions modal.
    Checks attempt limit, creates a pending attempt row, returns saved answers.
    """
    a = db.get(Assessment, assessment_id)
    if not a or a.status != "approved":
        raise HTTPException(404, "Assessment not found")

    if a.is_private:
        asgn = db.query(AssessmentAssignment).filter_by(
            assessment_id=assessment_id, candidate_id=user.id
        ).first()
        if not asgn:
            raise HTTPException(403, "This assessment has not been assigned to you")

    attempts_used = _attempt_count(assessment_id, user.id, db)
    max_allowed   = _max_allowed(a, user.id, db)
    if attempts_used >= max_allowed:
        raise HTTPException(403, f"Maximum {max_allowed} attempt(s) reached for this assessment")

    # Prevent duplicate in-progress attempt: only one open attempt at a time
    # An attempt is "open" if started_at is set but completed_at equals started_at (not yet submitted)
    # We handle this simply: allow start, increment attempt_number
    attempt_number = attempts_used + 1

    attempt = AssessmentAttempt(
        assessment_id  = assessment_id,
        candidate_id   = user.id,
        attempt_number = attempt_number,
        started_at     = datetime.utcnow(),
        completed_at   = datetime.utcnow(),   # placeholder; updated on submit
        score          = 0,
        level          = "not_verified",
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)

    # Return saved answers so the candidate can resume from last autosave
    saved = db.query(AssessmentSavedAnswers).filter_by(
        assessment_id=assessment_id, candidate_id=user.id
    ).first()

    return {
        "attempt_id":       attempt.id,
        "attempt_number":   attempt_number,
        "attempts_remaining": max(0, max_allowed - attempt_number),
        "duration_seconds": a.duration_minutes * 60,
        "saved_answers":    _json.loads(saved.answers_json) if saved else {},
    }


# ── Candidate: periodic answer save ──────────────────────────────────────────

@router.post("/{assessment_id}/save-answers")
def save_answers(
    assessment_id: int,
    data: AssessmentSaveAnswers,
    user: User = Depends(require_roles("candidate")),
    db: Session = Depends(get_db),
):
    """Upsert the candidate's current answers — survives browser crash."""
    a = db.get(Assessment, assessment_id)
    if not a:
        raise HTTPException(404, "Assessment not found")

    if a.is_private:
        asgn = db.query(AssessmentAssignment).filter_by(
            assessment_id=assessment_id, candidate_id=user.id
        ).first()
        if not asgn:
            raise HTTPException(403, "Not assigned")

    row = db.query(AssessmentSavedAnswers).filter_by(
        assessment_id=assessment_id, candidate_id=user.id
    ).first()
    if row:
        row.answers_json = _json.dumps(data.answers)
        row.saved_at     = datetime.utcnow()
    else:
        row = AssessmentSavedAnswers(
            assessment_id = assessment_id,
            candidate_id  = user.id,
            answers_json  = _json.dumps(data.answers),
        )
        db.add(row)
    db.commit()
    return {"saved": True, "saved_at": row.saved_at.isoformat()}


# ── Candidate: report a violation ────────────────────────────────────────────

@router.post("/{assessment_id}/violation")
def report_violation(
    assessment_id: int,
    data: AssessmentViolationReport,
    user: User = Depends(require_roles("candidate")),
    db: Session = Depends(get_db),
):
    """
    Frontend reports a tab-switch / blur / fullscreen-exit.
    Records the violation and returns current level.
    Level 3 triggers auto-submit (the client must then call /submit).
    """
    attempt = db.get(AssessmentAttempt, data.attempt_id)
    if not attempt or attempt.candidate_id != user.id or attempt.assessment_id != assessment_id:
        raise HTTPException(404, "Attempt not found")

    db.add(AssessmentViolation(
        attempt_id      = attempt.id,
        violation_type  = data.violation_type,
        violation_level = data.violation_level,
        details         = data.details,
    ))

    attempt.violation_count = (attempt.violation_count or 0) + 1

    if data.violation_level >= MAX_VIOLATIONS:
        attempt.is_flagged    = True
        attempt.flagged_reason = "Auto-flagged: reached maximum violations"

    db.commit()
    return {
        "violation_level":    data.violation_level,
        "total_violations":   attempt.violation_count,
        "must_auto_submit":   data.violation_level >= MAX_VIOLATIONS,
    }


# ── Assign candidates ────────────────────────────────────────────────────────

@router.post("/{assessment_id}/assign")
def assign_candidates(
    assessment_id: int,
    data: AssessmentAssign,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    a = db.get(Assessment, assessment_id)
    if not a:
        raise HTTPException(404, "Assessment not found")
    if user.role == "employer" and a.created_by != user.id:
        raise HTTPException(403, "You can only assign your own assessments")
    if not a.is_private:
        raise HTTPException(400, "Only private assessments can be assigned to specific candidates")

    added = []
    for cid in data.candidate_ids:
        candidate = db.get(User, cid)
        if not candidate or candidate.role not in ("candidate",):
            continue
        existing = db.query(AssessmentAssignment).filter_by(
            assessment_id=assessment_id, candidate_id=cid
        ).first()
        if existing:
            if data.deadline:
                existing.deadline = data.deadline
        else:
            db.add(AssessmentAssignment(
                assessment_id = assessment_id,
                candidate_id  = cid,
                assigned_by   = user.id,
                deadline      = data.deadline,
            ))
            added.append(cid)

    db.commit()
    return {"assigned": len(added), "candidate_ids": data.candidate_ids}


# ── Unassign candidate ───────────────────────────────────────────────────────

@router.delete("/{assessment_id}/assign/{candidate_id}", status_code=204)
def unassign_candidate(
    assessment_id: int,
    candidate_id: int,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    a = db.get(Assessment, assessment_id)
    if not a:
        raise HTTPException(404, "Assessment not found")
    if user.role == "employer" and a.created_by != user.id:
        raise HTTPException(403, "You can only manage your own assessments")
    row = db.query(AssessmentAssignment).filter_by(
        assessment_id=assessment_id, candidate_id=candidate_id
    ).first()
    if row:
        db.delete(row)
        db.commit()


# ── Employer: review a flagged attempt ──────────────────────────────────────

@router.patch("/{assessment_id}/attempts/{attempt_id}/review")
def review_attempt(
    assessment_id: int,
    attempt_id: int,
    data: AssessmentReview,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    a = db.get(Assessment, assessment_id)
    if not a:
        raise HTTPException(404, "Assessment not found")
    if not _employer_can_act_on_assessment(user, a, db):
        raise HTTPException(403, "Not your assessment")

    attempt = db.get(AssessmentAttempt, attempt_id)
    if not attempt or attempt.assessment_id != assessment_id:
        raise HTTPException(404, "Attempt not found")

    attempt.employer_reviewed = True
    attempt.employer_verdict  = data.verdict

    if data.grant_extra_attempt:
        asgn = db.query(AssessmentAssignment).filter_by(
            assessment_id=assessment_id, candidate_id=attempt.candidate_id
        ).first()
        if asgn:
            asgn.extra_attempts = (asgn.extra_attempts or 0) + 1

    db.commit()
    return {
        "attempt_id":    attempt_id,
        "verdict":       attempt.employer_verdict,
        "extra_granted": data.grant_extra_attempt,
    }


# ── Listing applicants (for assignment dropdown) ──────────────────────────────

@router.get("/listing/{listing_id}/applicants")
def listing_applicants(
    listing_id: int,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    listing = db.get(Apprenticeship, listing_id)
    if not listing:
        raise HTTPException(404, "Listing not found")
    if user.role == "employer" and listing.employer_id != user.id:
        raise HTTPException(403, "Not your listing")

    apps = db.query(Application).filter_by(apprenticeship_id=listing_id).all()
    result = []
    for app in apps:
        candidate = db.get(User, app.candidate_id)
        if candidate:
            result.append({
                "candidate_id":       candidate.id,
                "candidate_name":     candidate.name,
                "candidate_email":    candidate.email,
                "application_status": app.status,
                "match_score":        app.match_score,
            })
    return result


# ── My attempts ──────────────────────────────────────────────────────────────

@router.get("/my-attempts")
def my_attempts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(AssessmentAttempt, Assessment)
        .join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
        .filter(AssessmentAttempt.candidate_id == user.id)
        .order_by(AssessmentAttempt.completed_at.desc())
        .all()
    )
    by_assessment = {}
    for att, asm in rows:
        aid = att.assessment_id
        existing = by_assessment.get(aid)
        if existing is None or (att.completed_at and att.completed_at.isoformat() > existing["completed_at"]):
            by_assessment[aid] = {
                "assessment_id":  att.assessment_id,
                "attempt_id":     att.id,
                "attempt_number": att.attempt_number,
                "score":          att.score,
                "level":          att.level,
                "completed_at":   att.completed_at.isoformat() if att.completed_at else None,
                "title":          asm.title,
                "skill_id":       asm.skill_id,
                "is_flagged":     att.is_flagged,
            }
    return list(by_assessment.values())


# ── Get single assessment ────────────────────────────────────────────────────

@router.get("/{assessment_id}")
def get_assessment(
    assessment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    a = db.get(Assessment, assessment_id)
    if not a or a.status != "approved":
        raise HTTPException(404, "Assessment not found")

    if a.is_private:
        if user.role in ("employer", "admin"):
            if user.role == "employer" and a.created_by != user.id:
                raise HTTPException(403, "Not your assessment")
        else:
            assigned = db.query(AssessmentAssignment).filter_by(
                assessment_id=assessment_id, candidate_id=user.id
            ).first()
            if not assigned:
                raise HTTPException(403, "This assessment has not been assigned to you")

    include_correct = user.role in ("employer", "admin")
    return _serialize_assessment(a, db, include_questions=True, include_correct=include_correct)


# ── Update ───────────────────────────────────────────────────────────────────

@router.put("/{assessment_id}")
def update_assessment(
    assessment_id: int,
    data: AssessmentCreate,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    a = db.get(Assessment, assessment_id)
    if not a or a.created_by != user.id:
        raise HTTPException(404, "Assessment not found")

    a.title            = data.title
    a.description      = data.description
    a.difficulty       = data.difficulty if data.difficulty in ALLOWED_DIFFICULTIES else "medium"
    a.status           = data.status if data.status in {"draft", "approved"} else "approved"
    a.is_private       = data.is_private
    a.listing_id       = data.listing_id if data.is_private else None
    a.duration_minutes = data.duration_minutes
    a.max_attempts     = data.max_attempts

    db.query(AssessmentQuestion).filter_by(assessment_id=a.id).delete()
    for q in data.questions:
        qtype = q.get("question_type", "mcq")
        if qtype not in ALLOWED_Q_TYPES: qtype = "mcq"
        db.add(AssessmentQuestion(
            assessment_id  = a.id,
            question_type  = qtype,
            question       = q.get("question", ""),
            option_a       = q.get("option_a"),
            option_b       = q.get("option_b"),
            option_c       = q.get("option_c"),
            option_d       = q.get("option_d"),
            correct_option = q.get("correct_option"),
            model_answer   = q.get("model_answer"),
        ))

    db.commit()
    db.refresh(a)
    return _serialize_assessment(a, db, include_questions=True, include_correct=True)


# ── Delete ───────────────────────────────────────────────────────────────────

@router.delete("/{assessment_id}", status_code=204)
def delete_assessment(
    assessment_id: int,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    a = db.get(Assessment, assessment_id)
    if not a or a.created_by != user.id:
        raise HTTPException(404, "Assessment not found")
    db.delete(a)
    db.commit()


# ── Submit ───────────────────────────────────────────────────────────────────

@router.post("/{assessment_id}/submit")
def submit(
    assessment_id: int,
    data: AssessmentSubmit,
    user: User = Depends(require_roles("candidate")),
    db: Session = Depends(get_db),
):
    a = db.get(Assessment, assessment_id)
    if not a or a.status != "approved":
        raise HTTPException(404, "Assessment not found")

    if a.is_private:
        assigned = db.query(AssessmentAssignment).filter_by(
            assessment_id=assessment_id, candidate_id=user.id
        ).first()
        if not assigned:
            raise HTTPException(403, "This assessment has not been assigned to you")

    qs = db.query(AssessmentQuestion).filter_by(assessment_id=a.id).all()
    if not qs:
        raise HTTPException(400, "Assessment has no questions")

    mcq_qs   = [q for q in qs if q.question_type == "mcq"]
    other_qs = [q for q in qs if q.question_type != "mcq"]

    mcq_correct    = sum(
        1 for q in mcq_qs
        if data.answers.get(q.id, "").upper() == (q.correct_option or "").upper()
    )
    other_answered = sum(1 for q in other_qs if str(data.answers.get(q.id, "")).strip())

    total_score_items = len(qs)
    total_correct     = mcq_correct + other_answered
    score = round(total_correct / total_score_items * 100, 2) if total_score_items else 0
    level = level_for(score)

    # Find the open attempt created by /start (or fall back to creating one)
    attempt = None
    if data.attempt_id:
        attempt = db.get(AssessmentAttempt, data.attempt_id)
        if attempt and (attempt.candidate_id != user.id or attempt.assessment_id != assessment_id):
            attempt = None

    if attempt:
        # Update the existing open attempt
        attempt.score              = score
        attempt.level              = level
        attempt.completed_at       = datetime.utcnow()
        attempt.time_taken_seconds = data.time_taken_seconds
        attempt.auto_submitted     = data.auto_submitted
        attempt.violation_count    = data.violation_count
        attempt.answers_json       = _json.dumps(data.answers)
        if data.violation_count >= MAX_VIOLATIONS or data.auto_submitted:
            attempt.is_flagged     = True
            attempt.flagged_reason = "Auto-submitted due to violations" if data.auto_submitted else f"{data.violation_count} violation(s) recorded"
    else:
        # Fallback: candidate submitted without calling /start
        attempts_used = _attempt_count(assessment_id, user.id, db)
        max_allowed   = _max_allowed(a, user.id, db)
        if attempts_used >= max_allowed:
            raise HTTPException(403, f"Maximum {max_allowed} attempt(s) reached")

        attempt = AssessmentAttempt(
            assessment_id      = assessment_id,
            candidate_id       = user.id,
            attempt_number     = attempts_used + 1,
            started_at         = None,
            completed_at       = datetime.utcnow(),
            time_taken_seconds = data.time_taken_seconds,
            score              = score,
            level              = level,
            auto_submitted     = data.auto_submitted,
            violation_count    = data.violation_count,
            answers_json       = _json.dumps(data.answers),
            is_flagged         = data.violation_count >= MAX_VIOLATIONS or data.auto_submitted,
            flagged_reason     = "Auto-submitted due to violations" if (data.auto_submitted or data.violation_count >= MAX_VIOLATIONS) else None,
        )
        db.add(attempt)

    db.flush()

    # Clear saved answers after successful submit
    saved_row = db.query(AssessmentSavedAnswers).filter_by(
        assessment_id=assessment_id, candidate_id=user.id
    ).first()
    if saved_row:
        db.delete(saved_row)

    # For public assessments: auto-verify skill
    if not a.is_private:
        profile = db.query(CandidateProfile).filter_by(user_id=user.id).first()
        if profile and level != "not_verified":
            row = db.query(CandidateSkill).filter_by(
                candidate_id=profile.id, skill_id=a.skill_id
            ).first()
            if not row:
                row = CandidateSkill(
                    candidate_id=profile.id, skill_id=a.skill_id,
                    level=level, source="assessment", score=score,
                    verified=True, verified_at=datetime.utcnow(),
                )
                db.add(row)
            else:
                row.level = level; row.source = "assessment"; row.score = score
                row.verified = True; row.verified_at = datetime.utcnow()

    db.commit()
    db.refresh(attempt)

    attempts_used_now = _attempt_count(assessment_id, user.id, db)
    max_allowed       = _max_allowed(a, user.id, db)

    return {
        "attempt_id":          attempt.id,
        "attempt_number":      attempt.attempt_number,
        "score":               score,
        "level":               level,
        "correct":             total_correct,
        "total":               total_score_items,
        "is_flagged":          attempt.is_flagged,
        "auto_submitted":      attempt.auto_submitted,
        "attempts_remaining":  max(0, max_allowed - attempts_used_now),
    }


# ── AI answer evaluation ──────────────────────────────────────────────────────────────────

@router.post("/{assessment_id}/evaluate", dependencies=[Depends(require_roles("employer", "admin"))])
def evaluate_attempt_answers(
    assessment_id: int,
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    AI-assisted evaluation of a submitted attempt.
    MCQ: exact match against correct_option.
    Short/theory: Gemini 0-1 score against model_answer; fallback = 0.5 for non-empty.
    """
    import os
    import httpx as _httpx

    attempt = db.get(AssessmentAttempt, attempt_id)
    if not attempt or attempt.assessment_id != assessment_id:
        raise HTTPException(404, "Attempt not found")

    a = db.get(Assessment, assessment_id)
    if not a:
        raise HTTPException(404, "Assessment not found")
    if not _employer_can_act_on_assessment(current_user, a, db):
        raise HTTPException(403, "Not your assessment")

    qs = db.query(AssessmentQuestion).filter_by(assessment_id=assessment_id).all()
    answers: dict = _json.loads(attempt.answers_json) if attempt.answers_json else {}
    # answers keys may be int or str
    def get_ans(qid):
        return answers.get(qid) or answers.get(str(qid)) or answers.get(int(qid) if isinstance(qid, str) and qid.isdigit() else qid) or ""

    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    GEMINI_MODEL   = os.environ.get("GEMINI_MODEL", "gemini-1.5-flash")

    def _score_open(question_text: str, model_answer: str, candidate_answer: str) -> float:
        """Score an open-ended answer 0.0-1.0 using Gemini; fallback 0.5 for non-empty."""
        if not candidate_answer.strip():
            return 0.0
        if not GEMINI_API_KEY or not model_answer:
            return 0.5
        prompt = (
            f"You are a strict but fair examiner. Score the following candidate answer "
            f"against the model answer on a scale from 0.0 to 1.0.\n"
            f"Return ONLY a JSON object like: {{\"score\": 0.75}}\n\n"
            f"Question: {question_text}\n"
            f"Model Answer: {model_answer}\n"
            f"Candidate Answer: {candidate_answer}"
        )
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}"
            f":generateContent?key={GEMINI_API_KEY}"
        )
        try:
            with _httpx.Client(timeout=30.0) as client:
                resp = client.post(url, json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                })
                if resp.status_code != 200:
                    return 0.5
                raw = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                parsed = _json.loads(raw)
                s = float(parsed.get("score", 0.5))
                return max(0.0, min(1.0, s))
        except Exception:
            return 0.5

    total = len(qs)
    if total == 0:
        raise HTTPException(400, "Assessment has no questions")

    correct_sum = 0.0
    for q in qs:
        ans = get_ans(q.id)
        if q.question_type == "mcq":
            correct_sum += 1.0 if str(ans).upper() == str(q.correct_option or "").upper() else 0.0
        else:
            correct_sum += _score_open(q.question, q.model_answer or "", str(ans))

    score = round(correct_sum / total * 100, 1)
    lvl   = level_for(score)

    attempt.score = score
    attempt.level = lvl
    db.commit()
    db.refresh(attempt)

    return {"score": score, "level": lvl, "correct": round(correct_sum, 2), "total": total}


# ── Grant Second Round ────────────────────────────────────────────────────────

@router.post("/{assessment_id}/grant-second-round")
def grant_second_round(
    assessment_id: int,
    data: GrantSecondRoundRequest,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    """
    Employer grants a candidate additional attempt(s) for a second round.
    Optionally clones the assessment with fresh AI-generated questions.
    Records the grant in the assignment row.
    """
    a = db.get(Assessment, assessment_id)
    if not a:
        raise HTTPException(404, "Assessment not found")
    if not _employer_can_act_on_assessment(user, a, db):
        raise HTTPException(403, "Not your assessment")

    asgn = db.query(AssessmentAssignment).filter_by(
        assessment_id=assessment_id, candidate_id=data.candidate_id
    ).first()
    if not asgn:
        raise HTTPException(404, "Candidate is not assigned to this assessment")

    target_assessment_id = assessment_id  # may be replaced below if regenerating

    if data.regenerate_exam:
        # Clone the assessment with new questions (questions replaced by AI caller on frontend)
        # We create a new Assessment clone; questions will be populated separately via PUT
        cloned = Assessment(
            skill_id         = a.skill_id,
            title            = f"{a.title} (Second Round)",
            description      = a.description,
            difficulty       = a.difficulty,
            status           = "approved",
            created_by       = user.id,
            is_private       = True,
            listing_id       = a.listing_id,
            duration_minutes = a.duration_minutes,
            max_attempts     = data.extra_attempts,
        )
        db.add(cloned)
        db.flush()

        # Copy original questions as a starting point (employer can edit before confirming)
        original_qs = db.query(AssessmentQuestion).filter_by(assessment_id=assessment_id).all()
        for q in original_qs:
            db.add(AssessmentQuestion(
                assessment_id  = cloned.id,
                question_type  = q.question_type,
                question       = q.question,
                option_a       = q.option_a,
                option_b       = q.option_b,
                option_c       = q.option_c,
                option_d       = q.option_d,
                correct_option = q.correct_option,
                model_answer   = q.model_answer,
            ))

        # Assign the clone to the same candidate
        db.add(AssessmentAssignment(
            assessment_id = cloned.id,
            candidate_id  = data.candidate_id,
            assigned_by   = user.id,
            deadline      = datetime.fromisoformat(data.deadline) if data.deadline else None,
            extra_attempts = 0,
        ))

        asgn.second_round_assessment_id = cloned.id
        target_assessment_id = cloned.id
    else:
        # Reuse existing exam — just grant extra attempts
        asgn.extra_attempts = (asgn.extra_attempts or 0) + data.extra_attempts
        if data.deadline:
            try:
                asgn.deadline = datetime.fromisoformat(data.deadline)
            except ValueError:
                pass

    asgn.second_round_granted_at = datetime.utcnow()
    asgn.second_round_notes = data.notes or ""

    # Create a notification for the candidate
    from app.models import Notification
    listing = db.get(Apprenticeship, a.listing_id) if a.listing_id else None
    notif_msg = (
        f"The employer has granted you a Second Round opportunity for "
        f"'{a.title}'" +
        (f" ({listing.title})" if listing else "") +
        f". You now have {data.extra_attempts} additional attempt(s) available."
    )
    db.add(Notification(
        user_id = data.candidate_id,
        title   = "Second Round Assessment Available",
        message = notif_msg,
    ))

    db.commit()

    return {
        "granted": True,
        "extra_attempts_added": data.extra_attempts,
        "target_assessment_id": target_assessment_id,
        "regenerated": data.regenerate_exam,
        "cloned_id": target_assessment_id if data.regenerate_exam else None,
    }


# ── Set eligibility verdict ───────────────────────────────────────────────────

@router.patch("/{assessment_id}/eligibility")
def set_eligibility_verdict(
    assessment_id: int,
    data: SetEligibilityVerdictRequest,
    user: User = Depends(require_roles("employer", "admin")),
    db: Session = Depends(get_db),
):
    """
    Employer marks candidate as eligible / not_eligible / pending
    after reviewing all round results.
    """
    a = db.get(Assessment, assessment_id)
    if not a:
        raise HTTPException(404, "Assessment not found")
    if not _employer_can_act_on_assessment(user, a, db):
        raise HTTPException(403, "Not your assessment")

    allowed_verdicts = {"eligible", "not_eligible", "pending"}
    if data.verdict not in allowed_verdicts:
        raise HTTPException(400, f"verdict must be one of: {allowed_verdicts}")

    asgn = db.query(AssessmentAssignment).filter_by(
        assessment_id=assessment_id, candidate_id=data.candidate_id
    ).first()
    if not asgn:
        raise HTTPException(404, "Candidate assignment not found")

    asgn.eligibility_verdict    = data.verdict
    asgn.eligibility_decided_at = datetime.utcnow()
    db.commit()

    return {"candidate_id": data.candidate_id, "eligibility_verdict": data.verdict}
