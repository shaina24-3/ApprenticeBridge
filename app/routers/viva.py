"""
Viva (Round 2 Live Interview) Router
WebSocket signaling + REST endpoints for scheduling, monitoring, and reporting.
"""
import asyncio
import json
import logging
import os
import warnings
from datetime import datetime, timezone
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles, get_current_user
from app.config import GEMINI_API_KEY, GEMINI_MODEL
from app.database import get_db
from app.models import (
    User, VivaShortlist, VivaSession, VivaMonitoringEvent, VivaReport,
    Application, Apprenticeship, AssessmentAttempt, Assessment, AssessmentAssignment,
    Notification,
)
from app.schemas import (
    VivaShortlistCreate, VivaScheduleCreate,
    VivaMonitoringEventCreate, VivaReportCreate, VivaReportUpdate,
    VivaRespondRequest, VivaStatusUpdate,
)

router = APIRouter(prefix="/viva", tags=["Viva"])

# ── In-memory WebSocket room registry ────────────────────────────────────────
# room_id (str(session_id)) → {
#   "employer": WebSocket | None,
#   "candidate": WebSocket | None,
#   "pending_offers": list[dict],   # buffered offers waiting for the other peer (list to avoid clobber on renegotiation)
#   "pending_ice": list[dict],      # buffered ICE candidates waiting for peer
#   "interview_start_time": str | None,  # ISO string from DB
# }
_rooms: Dict[str, Dict] = {}


# ── Helper: simple HMAC token for WS auth ────────────────────────────────────
import hashlib
import hmac
import time

_WS_SECRET = os.getenv("VIVA_SIGNALING_SECRET", "")
if not _WS_SECRET:
    _WS_SECRET = "viva-dev-secret-change-in-prod"
    _env = os.getenv("APP_ENV", os.getenv("ENVIRONMENT", "")).lower()
    if _env in ("production", "prod", "staging"):
        # Hard failure in production — do not run with a known default key.
        raise RuntimeError(
            "VIVA_SIGNALING_SECRET is not set. "
            "This environment variable is required in production. "
            "Set it to a random secret before starting the server."
        )
    else:
        logger.error(
            "VIVA_SIGNALING_SECRET is not set. Using insecure development default. "
            "Set this environment variable before deploying to production."
        )
        warnings.warn(
            "VIVA_SIGNALING_SECRET is not set. Using insecure default. "
            "Set this environment variable in production.",
            RuntimeWarning,
            stacklevel=1,
        )

def _make_ws_token(user_id: int, session_id: int) -> str:
    exp = int(time.time()) + 3600  # 1 hour
    msg = f"{user_id}:{session_id}:{exp}"
    sig = hmac.new(_WS_SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()
    return f"{msg}:{sig}"

def _verify_ws_token(token: str):
    """Returns (user_id, session_id) or raises ValueError."""
    try:
        parts = token.split(":")
        if len(parts) != 4:
            raise ValueError("bad format")
        user_id, session_id, exp, sig = int(parts[0]), int(parts[1]), int(parts[2]), parts[3]
        if int(time.time()) > exp:
            raise ValueError("expired")
        msg = f"{user_id}:{session_id}:{exp}"
        expected = hmac.new(_WS_SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise ValueError("invalid signature")
        return user_id, session_id
    except (ValueError, IndexError) as e:
        raise ValueError(str(e))


# ── REST: Get WS token ────────────────────────────────────────────────────────
@router.get("/ws-token/{session_id}")
async def get_ws_token(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns a short-lived token for the WebSocket signaling connection."""
    session = db.query(VivaSession).filter(VivaSession.id == session_id).first()
    if not session:
        raise HTTPException(404, "Session not found")
    if current_user.id not in (session.employer_id, session.candidate_id):
        raise HTTPException(403, "Not authorized for this session")
    if session.status not in ("scheduled", "active"):
        raise HTTPException(400, "Session is not active")
    token = _make_ws_token(current_user.id, session_id)
    return {"token": token, "session_id": session_id}


# ── WebSocket: Signaling relay ────────────────────────────────────────────────
@router.websocket("/ws/{session_id}")
async def viva_signaling(
    websocket: WebSocket,
    session_id: int,
    token: str = Query(...),
    db: Session = Depends(get_db),
):
    """
    WebSocket signaling relay for WebRTC peer connection.
    Relays: offer, answer, ice-candidate, monitoring_event, warning, chat, control messages.
    Does NOT relay media — all A/V flows peer-to-peer.
    """
    # Validate token
    try:
        user_id, tok_session_id = _verify_ws_token(token)
        if tok_session_id != session_id:
            await websocket.close(code=4001)
            return
    except ValueError:
        await websocket.close(code=4003)
        return

    # Load session and determine role
    session = db.query(VivaSession).filter(VivaSession.id == session_id).first()
    if not session:
        await websocket.close(code=4004)
        return

    if user_id == session.employer_id:
        role = "employer"
    elif user_id == session.candidate_id:
        role = "candidate"
    else:
        await websocket.close(code=4003)
        return

    await websocket.accept()

    # Initialise room entry
    room_key = str(session_id)
    if room_key not in _rooms:
        _rooms[room_key] = {
            "employer": None,
            "candidate": None,
            "pending_offers": [],
            "pending_ice": [],
            "interview_start_time": None,
        }

    # Reconnection: replace old socket in room map
    _rooms[room_key][role] = websocket
    logger.info("[Viva] %s connected to room %s", role, room_key)

    # Mark session active when employer first connects
    db.refresh(session)
    if session.status == "scheduled" and role == "employer":
        session.status = "active"
        session.started_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(session)
        logger.info("[Viva] Session %s activated by employer", session_id)

    # Store the server-authoritative start time in the room
    if session.started_at:
        _rooms[room_key]["interview_start_time"] = session.started_at.isoformat()

    # Determine peer role
    peer_role = "candidate" if role == "employer" else "employer"
    peer_ws = _rooms[room_key].get(peer_role)

    # Count how many participants are now in the room
    participant_count = sum(1 for v in [_rooms[room_key]["employer"], _rooms[room_key]["candidate"]] if v is not None)

    # Notify peer that this participant joined
    if peer_ws:
        try:
            await peer_ws.send_text(json.dumps({
                "type": "peer_joined",
                "role": role,
                "participant_count": participant_count,
                "interview_start_time": _rooms[room_key].get("interview_start_time"),
            }))
            logger.info("[Viva] Sent peer_joined(%s) to %s in room %s", role, peer_role, room_key)
        except Exception:
            pass

    # Also notify the joiner if the peer is already present — so the employer
    # (regardless of who arrives second) always knows to initiate the offer.
    # FIX (finding 2): use a distinct type so the client can handle it without
    # re-entering the offer path triggered by peer_joined.
    if peer_ws:
        try:
            await websocket.send_text(json.dumps({
                "type": "peer_already_present",
                "role": peer_role,
                "participant_count": participant_count,
                "interview_start_time": _rooms[room_key].get("interview_start_time"),
            }))
            logger.info("[Viva] Sent peer_already_present(%s) to %s in room %s", peer_role, role, room_key)
        except Exception:
            pass

    # Flush buffered offer/ICE to the newly connected participant
    # (only messages sent FROM the other role, i.e. from peer_role)
    for buffered_offer in list(_rooms[room_key].get("pending_offers", [])):
        if buffered_offer.get("from") == peer_role:
            try:
                await websocket.send_text(json.dumps(buffered_offer))
                logger.info("[Viva] Flushed buffered offer to %s in room %s", role, room_key)
            except Exception:
                pass
    _rooms[room_key]["pending_offers"] = [
        m for m in _rooms[room_key].get("pending_offers", [])
        if m.get("from") != peer_role
    ]

    for ice_msg in list(_rooms[room_key].get("pending_ice", [])):
        if ice_msg.get("from") == peer_role:
            try:
                await websocket.send_text(json.dumps(ice_msg))
            except Exception:
                pass
    _rooms[room_key]["pending_ice"] = [
        m for m in _rooms[room_key].get("pending_ice", [])
        if m.get("from") != peer_role
    ]
    logger.info("[Viva] Flushed buffered ICE candidates to %s in room %s", role, room_key)

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = msg.get("type", "")

            # Relay signaling messages to the other peer
            if msg_type in ("offer", "answer", "ice-candidate", "chat", "control"):
                peer_ws = _rooms[room_key].get(peer_role)
                msg["from"] = role
                if peer_ws:
                    try:
                        await peer_ws.send_text(json.dumps(msg))
                        logger.info("[Viva] Relayed %s from %s to %s in room %s", msg_type, role, peer_role, room_key)
                    except Exception:
                        pass
                else:
                    # Peer not yet connected — buffer offer and ICE
                    if msg_type == "offer":
                        _rooms[room_key]["pending_offers"].append(msg)
                        logger.info("[Viva] Buffered offer from %s in room %s (peer absent)", role, room_key)
                    elif msg_type == "ice-candidate":
                        _rooms[room_key]["pending_ice"].append(msg)
                        logger.info("[Viva] Buffered ICE candidate from %s in room %s (peer absent)", role, room_key)

            # Monitoring events — save to DB
            elif msg_type == "monitoring_event" and role == "candidate":
                event_data = msg.get("data", {})
                event_type = event_data.get("event_type", "unknown")
                severity = event_data.get("severity", 1)
                details = event_data.get("details", "")

                # Save to DB
                db_session = db.query(VivaSession).filter(VivaSession.id == session_id).first()
                if db_session:
                    evt = VivaMonitoringEvent(
                        session_id=session_id,
                        event_type=event_type,
                        severity=severity,
                        details=details,
                        recorded_at=datetime.now(timezone.utc),
                    )
                    db.add(evt)
                    # Update counters
                    if event_type == "gaze_anomaly":
                        db_session.gaze_anomaly_count += 1
                    elif event_type == "face_missing":
                        db_session.face_missing_count += 1
                    elif event_type == "multi_face":
                        db_session.multi_face_count += 1
                    elif event_type == "screen_share_stopped":
                        db_session.screen_share_interruptions += 1
                    elif event_type == "warning_issued":
                        db_session.warning_count += 1
                        if db_session.warning_count >= 3:
                            db_session.is_flagged = True
                    db.commit()

                # Also relay to employer so dashboard updates live
                peer_ws = _rooms[room_key].get("employer")
                if peer_ws:
                    try:
                        msg["from"] = "candidate"
                        await peer_ws.send_text(json.dumps(msg))
                    except Exception:
                        pass

            # Warning relay (employer → candidate)
            elif msg_type == "warning" and role == "employer":
                peer_ws = _rooms[room_key].get("candidate")
                if peer_ws:
                    try:
                        msg["from"] = "employer"
                        await peer_ws.send_text(json.dumps(msg))
                    except Exception:
                        pass

            # End session control
            elif msg_type == "end_session":
                db_session = db.query(VivaSession).filter(VivaSession.id == session_id).first()
                if db_session and db_session.status == "active":
                    db_session.status = "completed"
                    db_session.ended_at = datetime.now(timezone.utc)
                    if db_session.started_at:
                        delta = db_session.ended_at - db_session.started_at
                        db_session.duration_seconds = int(delta.total_seconds())
                    db.commit()
                # Notify both peers
                for r in ("employer", "candidate"):
                    peer = _rooms[room_key].get(r)
                    if peer and peer != websocket:
                        try:
                            await peer.send_text(json.dumps({"type": "session_ended", "by": role}))
                        except Exception:
                            pass
                logger.info("[Viva] Session %s ended by %s", session_id, role)
                break

    except WebSocketDisconnect:
        pass
    finally:
        if room_key in _rooms:
            _rooms[room_key][role] = None
            # Notify peer of disconnect
            peer_ws = _rooms[room_key].get(peer_role)
            if peer_ws:
                try:
                    await peer_ws.send_text(json.dumps({"type": "peer_left", "role": role}))
                except Exception:
                    pass
            # Clean up room if both disconnected
            if not _rooms[room_key].get("employer") and not _rooms[room_key].get("candidate"):
                del _rooms[room_key]
            logger.info("[Viva] %s disconnected from room %s", role, room_key)


# ── REST: Employer — Shortlist a candidate ────────────────────────────────────
@router.post("/shortlist", dependencies=[Depends(require_roles("employer", "admin"))])
def shortlist_candidate(
    body: VivaShortlistCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Verify candidate applied to this listing
    app = db.query(Application).filter(
        Application.apprenticeship_id == body.listing_id,
        Application.candidate_id == body.candidate_id,
    ).first()
    if not app:
        raise HTTPException(400, "Candidate has not applied to this listing")

    # Check listing belongs to this employer
    listing = db.query(Apprenticeship).filter(
        Apprenticeship.id == body.listing_id,
        Apprenticeship.employer_id == current_user.id,
    ).first()
    if not listing:
        raise HTTPException(403, "Not your listing")

    existing = db.query(VivaShortlist).filter(
        VivaShortlist.listing_id == body.listing_id,
        VivaShortlist.candidate_id == body.candidate_id,
    ).first()
    if existing:
        raise HTTPException(409, "Already shortlisted")

    sl = VivaShortlist(
        listing_id=body.listing_id,
        candidate_id=body.candidate_id,
        employer_id=current_user.id,
        notes=body.notes,
    )
    db.add(sl)
    db.commit()
    db.refresh(sl)
    return {"id": sl.id, "shortlisted_at": sl.shortlisted_at.isoformat()}


@router.delete("/shortlist/{shortlist_id}", dependencies=[Depends(require_roles("employer", "admin"))])
def remove_shortlist(
    shortlist_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sl = db.query(VivaShortlist).filter(
        VivaShortlist.id == shortlist_id,
        VivaShortlist.employer_id == current_user.id,
    ).first()
    if not sl:
        raise HTTPException(404, "Shortlist entry not found")
    db.delete(sl)
    db.commit()
    return {"deleted": True}


# ── REST: Employer — Get shortlisted candidates ───────────────────────────────
@router.get("/shortlist")
def get_shortlisted(
    listing_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(VivaShortlist).filter(VivaShortlist.employer_id == current_user.id)
    if listing_id:
        q = q.filter(VivaShortlist.listing_id == listing_id)
    shortlists = q.all()

    result = []
    for sl in shortlists:
        candidate = db.query(User).filter(User.id == sl.candidate_id).first()
        listing = db.query(Apprenticeship).filter(Apprenticeship.id == sl.listing_id).first()
        # Find associated session if any
        session = db.query(VivaSession).filter(
            VivaSession.shortlist_id == sl.id
        ).order_by(VivaSession.created_at.desc()).first()

        result.append({
            "shortlist_id": sl.id,
            "candidate_id": sl.candidate_id,
            "candidate_name": candidate.name if candidate else "Unknown",
            "candidate_email": candidate.email if candidate else "",
            "listing_id": sl.listing_id,
            "listing_title": listing.title if listing else "Unknown",
            "shortlisted_at": sl.shortlisted_at.isoformat(),
            "notes": sl.notes,
            "session": {
                "id": session.id,
                "status": session.status,
                "scheduled_at": session.scheduled_at.isoformat() if session and session.scheduled_at else None,
                "started_at": session.started_at.isoformat() if session and session.started_at else None,
                "ended_at": session.ended_at.isoformat() if session and session.ended_at else None,
                "duration_seconds": session.duration_seconds,
                "warning_count": session.warning_count,
                "is_flagged": session.is_flagged,
                "gaze_anomaly_count": session.gaze_anomaly_count,
                "screen_share_interruptions": session.screen_share_interruptions,
            } if session else None,
        })
    return result


# ── REST: Schedule a viva session ─────────────────────────────────────────────
@router.post("/sessions", dependencies=[Depends(require_roles("employer", "admin"))])
def schedule_session(
    body: VivaScheduleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sl = db.query(VivaShortlist).filter(
        VivaShortlist.id == body.shortlist_id,
        VivaShortlist.employer_id == current_user.id,
    ).first()
    if not sl:
        raise HTTPException(404, "Shortlist entry not found or not yours")

    # Check no active/scheduled session already exists
    existing = db.query(VivaSession).filter(
        VivaSession.shortlist_id == body.shortlist_id,
        VivaSession.status.in_(["scheduled", "active"]),
    ).first()
    if existing:
        raise HTTPException(409, "A session is already scheduled for this candidate")

    sched = None
    if body.scheduled_at:
        try:
            sched = datetime.fromisoformat(body.scheduled_at.replace("Z", "+00:00"))
        except ValueError:
            pass

    session = VivaSession(
        shortlist_id=sl.id,
        listing_id=sl.listing_id,
        candidate_id=sl.candidate_id,
        employer_id=current_user.id,
        scheduled_at=sched,
        status="scheduled",
        duration_minutes=body.duration_minutes,
        interview_instructions=body.interview_instructions,
        employer_message=body.employer_message,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    try:
        listing = db.query(Apprenticeship).filter(Apprenticeship.id == session.listing_id).first() if session.listing_id else None
        employer_user = db.query(User).filter(User.id == current_user.id).first()
        sched_str = session.scheduled_at.strftime('%d %b %Y, %H:%M') if session.scheduled_at else 'TBC'
        db.add(Notification(
            user_id=session.candidate_id,
            title="Round 2 Interview Invitation",
            message=(
                f"You have been invited for a Round 2 Live Viva interview for "
                f"'{listing.title if listing else 'an apprenticeship'}' with "
                f"{employer_user.name if employer_user else 'your employer'}. "
                f"Scheduled: {sched_str}. Check My Interviews for details."
            ),
        ))
        db.commit()
    except Exception as e:
        print(f"Warning: could not create notification: {e}")
    return {"session_id": session.id, "status": session.status, "scheduled_at": session.scheduled_at.isoformat() if session.scheduled_at else None}


# ── REST: Get employer's sessions ─────────────────────────────────────────────
@router.get("/sessions")
def get_sessions(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role == "employer":
        sessions = db.query(VivaSession).filter(
            VivaSession.employer_id == current_user.id
        ).order_by(VivaSession.created_at.desc()).all()
    elif current_user.role == "candidate":
        sessions = db.query(VivaSession).filter(
            VivaSession.candidate_id == current_user.id,
        ).order_by(VivaSession.scheduled_at.asc()).all()
    else:
        sessions = []

    result = []
    for s in sessions:
        candidate = db.query(User).filter(User.id == s.candidate_id).first()
        employer = db.query(User).filter(User.id == s.employer_id).first()
        listing = db.query(Apprenticeship).filter(Apprenticeship.id == s.listing_id).first()
        report = db.query(VivaReport).filter(VivaReport.session_id == s.id).first()
        events = db.query(VivaMonitoringEvent).filter(
            VivaMonitoringEvent.session_id == s.id
        ).order_by(VivaMonitoringEvent.recorded_at.desc()).limit(20).all()

        result.append({
            "session_id": s.id,
            "shortlist_id": s.shortlist_id,
            "listing_id": s.listing_id,
            "listing_title": listing.title if listing else "Unknown",
            "candidate_id": s.candidate_id,
            "candidate_name": candidate.name if candidate else "Unknown",
            "candidate_email": candidate.email if candidate else "",
            "employer_id": s.employer_id,
            "employer_name": employer.name if employer else "Unknown",
            "scheduled_at": s.scheduled_at.isoformat() if s.scheduled_at else None,
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "ended_at": s.ended_at.isoformat() if s.ended_at else None,
            "status": s.status,
            "candidate_response": s.candidate_response if hasattr(s, 'candidate_response') else None,
            "interview_instructions": s.interview_instructions if hasattr(s, 'interview_instructions') else None,
            "employer_message": s.employer_message if hasattr(s, 'employer_message') else None,
            "duration_seconds": s.duration_seconds,
            "gaze_anomaly_count": s.gaze_anomaly_count,
            "face_missing_count": s.face_missing_count,
            "multi_face_count": s.multi_face_count,
            "screen_share_interruptions": s.screen_share_interruptions,
            "warning_count": s.warning_count,
            "is_flagged": s.is_flagged,
            "report": {
                "id": report.id,
                "technical_rating": report.technical_rating,
                "communication_rating": report.communication_rating,
                "problem_solving_rating": report.problem_solving_rating,
                "employer_feedback": report.employer_feedback,
                "ai_summary": report.ai_summary,
                "final_decision": report.final_decision,
            } if report else None,
            "recent_events": [
                {
                    "event_type": e.event_type,
                    "severity": e.severity,
                    "details": e.details,
                    "recorded_at": e.recorded_at.isoformat(),
                } for e in events
            ],
        })
    return result


# ── REST: Get single session detail ───────────────────────────────────────────
@router.get("/sessions/{session_id}")
def get_session_detail(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = db.query(VivaSession).filter(VivaSession.id == session_id).first()
    if not s:
        raise HTTPException(404, "Session not found")
    if current_user.id not in (s.employer_id, s.candidate_id):
        raise HTTPException(403, "Not authorized")

    all_events = db.query(VivaMonitoringEvent).filter(
        VivaMonitoringEvent.session_id == session_id
    ).order_by(VivaMonitoringEvent.recorded_at.asc()).all()

    candidate = db.query(User).filter(User.id == s.candidate_id).first()
    employer = db.query(User).filter(User.id == s.employer_id).first()
    listing = db.query(Apprenticeship).filter(Apprenticeship.id == s.listing_id).first()
    report = db.query(VivaReport).filter(VivaReport.session_id == session_id).first()

    return {
        "session_id": s.id,
        "listing_title": listing.title if listing else "Unknown",
        "candidate_name": candidate.name if candidate else "Unknown",
        "candidate_email": candidate.email if candidate else "",
        "employer_name": employer.name if employer else "Unknown",
        "scheduled_at": s.scheduled_at.isoformat() if s.scheduled_at else None,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        "status": s.status,
        "duration_seconds": s.duration_seconds,
        "gaze_anomaly_count": s.gaze_anomaly_count,
        "face_missing_count": s.face_missing_count,
        "multi_face_count": s.multi_face_count,
        "screen_share_interruptions": s.screen_share_interruptions,
        "warning_count": s.warning_count,
        "is_flagged": s.is_flagged,
        "monitoring_events": [
            {
                "event_type": e.event_type,
                "severity": e.severity,
                "details": e.details,
                "recorded_at": e.recorded_at.isoformat(),
            } for e in all_events
        ],
        "report": {
            "id": report.id,
            "technical_rating": report.technical_rating,
            "communication_rating": report.communication_rating,
            "problem_solving_rating": report.problem_solving_rating,
            "employer_feedback": report.employer_feedback,
            "ai_summary": report.ai_summary,
            "final_decision": report.final_decision,
            "created_at": report.created_at.isoformat(),
        } if report else None,
    }


# ── REST: Employer — Get applicants for a listing (for shortlisting UI) ───────
@router.get("/listing/{listing_id}/applicants")
def get_listing_applicants_for_viva(
    listing_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in ("employer", "admin"):
        raise HTTPException(403, "Employer only")

    listing = db.query(Apprenticeship).filter(
        Apprenticeship.id == listing_id,
        Apprenticeship.employer_id == current_user.id,
    ).first()
    if not listing:
        raise HTTPException(403, "Not your listing")

    apps = db.query(Application).filter(
        Application.apprenticeship_id == listing_id,
    ).all()

    # Find the assessment linked to this listing
    listing_assessment = db.query(Assessment).filter(
        Assessment.listing_id == listing_id,
    ).first()

    result = []
    for app in apps:
        candidate = db.query(User).filter(User.id == app.candidate_id).first()
        already_shortlisted = db.query(VivaShortlist).filter(
            VivaShortlist.listing_id == listing_id,
            VivaShortlist.candidate_id == app.candidate_id,
        ).first()

        eligibility_verdict = None
        r1_pass = False
        assessment_score = None

        if listing_assessment:
            asgn = db.query(AssessmentAssignment).filter(
                AssessmentAssignment.assessment_id == listing_assessment.id,
                AssessmentAssignment.candidate_id == app.candidate_id,
            ).first()
            if asgn:
                eligibility_verdict = asgn.eligibility_verdict

            best_attempt = (
                db.query(AssessmentAttempt)
                .filter(
                    AssessmentAttempt.assessment_id == listing_assessment.id,
                    AssessmentAttempt.candidate_id == app.candidate_id,
                )
                .order_by(AssessmentAttempt.score.desc())
                .first()
            )
            if best_attempt:
                assessment_score = best_attempt.score
                r1_pass = best_attempt.score >= 50
        else:
            # No listing-linked assessment: fall back to any attempt >= 50
            r1_attempt = db.query(AssessmentAttempt).filter(
                AssessmentAttempt.candidate_id == app.candidate_id,
                AssessmentAttempt.score >= 50,
            ).first()
            r1_pass = r1_attempt is not None

        result.append({
            "candidate_id": app.candidate_id,
            "candidate_name": candidate.name if candidate else "Unknown",
            "candidate_email": candidate.email if candidate else "",
            "application_status": app.status,
            "match_score": app.match_score,
            "r1_passed": r1_pass,
            "already_shortlisted": already_shortlisted is not None,
            "shortlist_id": already_shortlisted.id if already_shortlisted else None,
            "eligibility_verdict": eligibility_verdict,
            "assessment_score": assessment_score,
        })
    return result


# ── REST: Save/update monitoring event ────────────────────────────────────────
@router.post("/sessions/{session_id}/events", dependencies=[Depends(get_current_user)])
def record_monitoring_event(
    session_id: int,
    body: VivaMonitoringEventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = db.query(VivaSession).filter(VivaSession.id == session_id).first()
    if not s:
        raise HTTPException(404, "Session not found")
    if current_user.id not in (s.employer_id, s.candidate_id):
        raise HTTPException(403, "Not authorized")

    evt = VivaMonitoringEvent(
        session_id=session_id,
        event_type=body.event_type,
        severity=body.severity,
        details=body.details,
        recorded_at=datetime.now(timezone.utc),
    )
    db.add(evt)

    # Update session counters
    if body.event_type == "gaze_anomaly":
        s.gaze_anomaly_count += 1
    elif body.event_type == "face_missing":
        s.face_missing_count += 1
    elif body.event_type == "multi_face":
        s.multi_face_count += 1
    elif body.event_type == "screen_share_stopped":
        s.screen_share_interruptions += 1
    elif body.event_type == "warning_issued":
        s.warning_count += 1
        if s.warning_count >= 3:
            s.is_flagged = True

    db.commit()
    return {"recorded": True, "session_warnings": s.warning_count, "is_flagged": s.is_flagged}


# ── REST: Create / Update interview report ────────────────────────────────────
@router.post("/sessions/{session_id}/report", dependencies=[Depends(require_roles("employer", "admin"))])
def create_report(
    session_id: int,
    body: VivaReportCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = db.query(VivaSession).filter(
        VivaSession.id == session_id,
        VivaSession.employer_id == current_user.id,
    ).first()
    if not s:
        raise HTTPException(404, "Session not found or not yours")

    existing = db.query(VivaReport).filter(VivaReport.session_id == session_id).first()
    if existing:
        # Update
        for field in ("technical_rating", "communication_rating", "problem_solving_rating",
                      "employer_feedback", "final_decision"):
            val = getattr(body, field, None)
            if val is not None:
                setattr(existing, field, val)
        existing.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(existing)
        return {"report_id": existing.id, "updated": True}

    report = VivaReport(
        session_id=session_id,
        listing_id=s.listing_id,
        candidate_id=s.candidate_id,
        employer_id=current_user.id,
        technical_rating=body.technical_rating,
        communication_rating=body.communication_rating,
        problem_solving_rating=body.problem_solving_rating,
        employer_feedback=body.employer_feedback,
        final_decision=body.final_decision,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return {"report_id": report.id, "created": True}


@router.patch("/sessions/{session_id}/report", dependencies=[Depends(require_roles("employer", "admin"))])
def update_report(
    session_id: int,
    body: VivaReportUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report = db.query(VivaReport).join(VivaSession).filter(
        VivaReport.session_id == session_id,
        VivaSession.employer_id == current_user.id,
    ).first()
    if not report:
        raise HTTPException(404, "Report not found")

    for field in ("technical_rating", "communication_rating", "problem_solving_rating",
                  "employer_feedback", "final_decision"):
        val = getattr(body, field, None)
        if val is not None:
            setattr(report, field, val)
    report.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"updated": True}


# ── REST: AI summary generation for a report ─────────────────────────────────
@router.post("/sessions/{session_id}/ai-summary", dependencies=[Depends(require_roles("employer", "admin"))])
async def generate_ai_summary(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = db.query(VivaSession).filter(
        VivaSession.id == session_id,
        VivaSession.employer_id == current_user.id,
    ).first()
    if not s:
        raise HTTPException(404, "Session not found or not yours")

    report = db.query(VivaReport).filter(VivaReport.session_id == session_id).first()
    candidate = db.query(User).filter(User.id == s.candidate_id).first()
    listing = db.query(Apprenticeship).filter(Apprenticeship.id == s.listing_id).first()

    # Build context for Gemini
    duration_min = round(s.duration_seconds / 60) if s.duration_seconds else 0
    summary_prompt = f"""You are an HR assistant helping summarize a live viva (oral examination) interview.

Interview context:
- Candidate: {candidate.name if candidate else 'Unknown'}
- Role: {listing.title if listing else 'Unknown'}
- Duration: {duration_min} minutes
- Technical rating: {report.technical_rating if report else 'N/A'}/5
- Communication rating: {report.communication_rating if report else 'N/A'}/5
- Problem-solving rating: {report.problem_solving_rating if report else 'N/A'}/5
- Employer feedback: {report.employer_feedback if report and report.employer_feedback else 'None provided'}
- Monitoring: {s.gaze_anomaly_count} gaze anomalies, {s.face_missing_count} face-missing events, {s.screen_share_interruptions} screen-share interruptions, {s.warning_count} warnings issued
- Flagged for review: {s.is_flagged}

Write a concise 3-4 sentence professional interview summary suitable for an HR file. Focus on observable performance indicators only. Do not make definitive hiring recommendations — the employer makes that decision. Do not speculate about candidate intent from monitoring events."""

    ai_summary = "AI summary unavailable."
    if GEMINI_API_KEY:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                    params={"key": GEMINI_API_KEY},
                    json={"contents": [{"parts": [{"text": summary_prompt}]}]},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    ai_summary = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception:
            pass

    # Save to report
    if report:
        report.ai_summary = ai_summary
        report.updated_at = datetime.now(timezone.utc)
        db.commit()
    elif s.status == "completed":
        new_report = VivaReport(
            session_id=session_id,
            listing_id=s.listing_id,
            candidate_id=s.candidate_id,
            employer_id=current_user.id,
            ai_summary=ai_summary,
        )
        db.add(new_report)
        db.commit()

    return {"ai_summary": ai_summary}


# ── REST: End a session (REST fallback if WS unavailable) ────────────────────
@router.post("/sessions/{session_id}/end", dependencies=[Depends(require_roles("employer", "admin"))])
def end_session(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    s = db.query(VivaSession).filter(
        VivaSession.id == session_id,
        VivaSession.employer_id == current_user.id,
    ).first()
    if not s:
        raise HTTPException(404, "Session not found or not yours")
    if s.status not in ("active", "scheduled"):
        raise HTTPException(400, "Session already ended")
    s.status = "completed"
    s.ended_at = datetime.now(timezone.utc)
    if s.started_at:
        delta = s.ended_at - s.started_at
        s.duration_seconds = int(delta.total_seconds())
    db.commit()
    return {"ended": True, "duration_seconds": s.duration_seconds}


# ── REST: Candidate — Accept or decline an interview invitation ───────────────
@router.patch("/sessions/{session_id}/respond")
def respond_to_session(
    session_id: int,
    body: VivaRespondRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "candidate":
        raise HTTPException(403, "Candidates only")
    s = db.query(VivaSession).filter(
        VivaSession.id == session_id,
        VivaSession.candidate_id == current_user.id,
    ).first()
    if not s:
        raise HTTPException(404, "Session not found")
    if body.response not in ("accepted", "declined"):
        raise HTTPException(400, "response must be 'accepted' or 'declined'")
    s.candidate_response = body.response
    s.candidate_responded_at = datetime.now(timezone.utc)
    if body.response == "declined":
        s.status = "cancelled"
    db.commit()
    try:
        candidate_user = db.query(User).filter(User.id == current_user.id).first()
        db.add(Notification(
            user_id=s.employer_id,
            title="Candidate responded to interview",
            message=f"{candidate_user.name if candidate_user else 'A candidate'} has {body.response} the Round 2 interview invitation.",
        ))
        db.commit()
    except Exception as e:
        print(f"Warning: notification error: {e}")
    return {"responded": True, "response": body.response}


# ── REST: Employer — Cancel or reschedule a session ───────────────────────────
@router.patch("/sessions/{session_id}/status")
def update_session_status(
    session_id: int,
    body: VivaStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in ("employer", "admin"):
        raise HTTPException(403, "Employers only")
    s = db.query(VivaSession).filter(
        VivaSession.id == session_id,
        VivaSession.employer_id == current_user.id,
    ).first()
    if not s:
        raise HTTPException(404, "Session not found or not yours")
    if body.status == "cancelled":
        s.status = "cancelled"
        try:
            db.add(Notification(
                user_id=s.candidate_id,
                title="Interview Cancelled",
                message="Your Round 2 interview has been cancelled by the employer.",
            ))
        except Exception as e:
            print(f"Warning: notification error: {e}")
    elif body.status == "scheduled" and body.scheduled_at:
        s.scheduled_at = datetime.fromisoformat(body.scheduled_at.replace("Z", "+00:00"))
        s.candidate_response = None
        try:
            db.add(Notification(
                user_id=s.candidate_id,
                title="Interview Rescheduled",
                message=f"Your Round 2 interview has been rescheduled to {s.scheduled_at.strftime('%d %b %Y, %H:%M')}.",
            ))
        except Exception as e:
            print(f"Warning: notification error: {e}")
    db.commit()
    return {"updated": True, "status": s.status}
