# Round 2: Live Viva & Remote Interview Proctoring — Implementation Summary

**Date:** November 2026  
**Build status:** ✅ Frontend `npm run build` — SUCCESS (exit 0)  
**Backend import:** ✅ `from app.routers.viva import router` — OK

---

## Files Changed

### Backend

| File | Change |
|------|--------|
| `app/models.py` | Appended 4 new SQLAlchemy models after `AuditLog` |
| `app/schemas.py` | Appended 5 new Pydantic schemas after `NotificationOut` |
| `app/routers/viva.py` | **NEW FILE** — 778 lines, full viva router |
| `app/main.py` | Registered viva_router + added new models to create_all import |

### Frontend

| File | Change |
|------|--------|
| `lib/api.js` | Appended `vivaApi` export with 13 methods |
| `components/ApprenticeBridgeApp.jsx` | Added icons, vivaApi import, sidebar tabs, tab content, 3 new view components |

---

## New Database Tables

| Table | Purpose |
|-------|---------|
| `viva_shortlists` | Employer-shortlisted Round 1 passers for viva |
| `viva_sessions` | Scheduled/active/completed interview sessions with monitoring counters |
| `viva_monitoring_events` | Individual timestamped gaze/face/screen-share events |
| `viva_reports` | Post-interview evaluation reports with ratings + AI summary |

Tables are auto-created by SQLAlchemy on backend startup (`Base.metadata.create_all`).

---

## New API Endpoints

### REST (`/viva`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| GET | `/viva/ws-token/{session_id}` | any | Issue short-lived HMAC token for WS auth |
| POST | `/viva/shortlist` | employer | Shortlist a candidate for viva |
| DELETE | `/viva/shortlist/{id}` | employer | Remove from shortlist |
| GET | `/viva/shortlist` | employer | List shortlisted candidates (optionally by listing) |
| GET | `/viva/listing/{listing_id}/applicants` | employer | Applicants eligible for shortlisting |
| POST | `/viva/sessions` | employer | Schedule a viva session |
| GET | `/viva/sessions` | any | List sessions (employer: all; candidate: scheduled/active only) |
| GET | `/viva/sessions/{id}` | any | Full session detail with monitoring events |
| POST | `/viva/sessions/{id}/events` | any | Record a monitoring event (REST fallback) |
| POST | `/viva/sessions/{id}/report` | employer | Create interview report |
| PATCH | `/viva/sessions/{id}/report` | employer | Update interview report |
| POST | `/viva/sessions/{id}/ai-summary` | employer | Generate Gemini AI summary |
| POST | `/viva/sessions/{id}/end` | employer | End session (REST fallback if WS unavailable) |

### WebSocket

| Path | Purpose |
|------|---------|
| `ws://host/viva/ws/{session_id}?token={token}` | WebRTC signaling relay — relays offer/answer/ICE, monitoring events, warnings, chat, end_session |

---

## New Frontend Components

### `VivaLiveDashboardView` (Employer portal — "Live Viva / Interviews" tab)
- **Sub-tab 1: Shortlist Candidates** — select a listing, view applicants, shortlist R1 passers
- **Sub-tab 2: Manage Interviews** — view shortlisted candidates, schedule sessions, start/rejoin/view completed interviews
- **Report Panel** — star ratings (Technical/Communication/Problem-solving), feedback textarea, final decision (Select/Hold/Reject), AI summary generation

### `LiveVivaRoomView` (Fullscreen interview room, shared by employer and candidate)
- Employer self-video + candidate remote video
- Candidate screen-share video panel
- Countdown-up interview timer
- Mic/camera toggle buttons
- End Interview button
- Live monitoring events feed (employer side)
- WebRTC connection via native `RTCPeerConnection` + Google STUN servers
- WebSocket signaling via `/viva/ws/{id}?token=...`

### `CandidateVivaView` (Candidate portal — "My Interviews" tab)
- Lists scheduled and active sessions
- Consent modal (camera, screen share, gaze monitoring disclosure, no recording policy)
- MediaPipe FaceLandmarker gaze monitoring (loaded from CDN, graceful degradation if unavailable)
- 3-level warning system (amber → orange → rose, no auto-terminate)
- Screen sharing via `getDisplayMedia`, warning if sharing stops
- Sends monitoring events over WebSocket to employer in real time

---

## WebRTC Architecture

```
Employer Browser ──WS──► FastAPI /viva/ws/{id} ◄──WS── Candidate Browser
                              (signaling relay)
                                    ↓
                         Records monitoring events
                         to viva_monitoring_events

Employer Browser ◄═════════ WebRTC P2P ═════════► Candidate Browser
              (audio + video + screen share — peer-to-peer, never touches server)
```

No video/audio is recorded or retained on the server — only event metadata (timestamps, event type).

---

## Security

- WebSocket auth: HMAC-SHA256 signed token (`user_id:session_id:exp:sig`), 1-hour expiry
- All REST endpoints check `current_user.id` matches `employer_id` or `candidate_id`
- Shortlisting validates candidate applied to the listing
- Session scheduling validates shortlist belongs to requesting employer
- Monitoring events only accepted from session participants
- `VIVA_SIGNALING_SECRET` env var (defaults to dev value — change in production)

---

## Known Limitations

1. **STUN only**: Uses Google STUN servers. In production behind strict NAT/firewalls, a TURN server may be needed for reliable P2P.
2. **In-memory room registry**: `_rooms` dict in `viva.py` is per-process. Under multi-worker uvicorn, peers must connect to the same worker. For production scale, replace with Redis pub/sub.
3. **MediaPipe CDN**: Gaze monitoring loads from `cdn.jsdelivr.net` at runtime. If blocked by network policy, monitoring degrades gracefully (feature still works, just without gaze detection).
4. **Mid-call refresh**: Refreshing the browser during an active WebRTC call disconnects the peer connection. The candidate must rejoin via the "Join Interview" button.
