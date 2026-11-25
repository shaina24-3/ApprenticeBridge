# Viva Investigation — ApprenticeBridge Round 2 (Live Viva & Proctoring)

**Date:** Investigation completed before planning pass  
**Scope:** Read-only audit of both repos for all context required to implement Round 2.

---

## SECTION 1 — BACKEND FINDINGS

### Q1. All models in `app/models.py` and their fields

The file uses SQLAlchemy 2.0 `Mapped` / `mapped_column` style throughout. Models in order:

| Model | Table | Key Fields |
|---|---|---|
| `User` | `users` | id, name, email, password_hash, role, is_active, photo_url, created_at |
| `CandidateProfile` | `candidate_profiles` | id, user_id (FK→users), education, interests, experience, trades, location, resume_url, resume_filename, resume_checksum, updated_at |
| `EmployerProfile` | `employer_profiles` | id, user_id (FK→users), company_name, description, location, website, updated_at |
| `InstituteProfile` | `institute_profiles` | id, user_id (FK→users), institute_name, description, location, updated_at |
| `Skill` | `skills` | id, name, category, trade, skill_type |
| `CandidateSkill` | `candidate_skills` | id, candidate_id, skill_id, level, source, score, verified, verified_at; UC(candidate_id, skill_id) |
| `Certification` | `certifications` | id, name, description |
| `CandidateCertification` | `candidate_certifications` | id, candidate_id, certification_id, verified |
| `Apprenticeship` | `apprenticeships` | id, employer_id (FK→users), title, description, category, location, work_mode, education_requirement, interest_keywords, experience_requirement, status, created_at, updated_at |
| `ApprenticeshipSkill` | `apprenticeship_skills` | id, apprenticeship_id, skill_id, required_level, mandatory; UC(apprenticeship_id, skill_id) |
| `ApprenticeshipCertification` | `apprenticeship_certifications` | id, apprenticeship_id, certification_id, mandatory; UC(apprenticeship_id, certification_id) |
| `Application` | `applications` | id, apprenticeship_id (FK→apprenticeships), candidate_id (FK→users), status, match_score, created_at, updated_at; UC(apprenticeship_id, candidate_id) |
| `Assessment` | `assessments` | id, skill_id, title, description, difficulty, status, created_by (FK→users), created_at, is_private, listing_id (FK→apprenticeships, SET NULL), duration_minutes, max_attempts |
| `AssessmentAssignment` | `assessment_assignments` | id, assessment_id, candidate_id (FK→users), assigned_by (FK→users), deadline, assigned_at, extra_attempts; UC(assessment_id, candidate_id) |
| `AssessmentAttempt` | `assessment_attempts` | id, assessment_id, candidate_id, attempt_number, started_at, completed_at, time_taken_seconds, score, level, violation_count, is_flagged, flagged_reason, auto_submitted, answers_json, employer_reviewed, employer_verdict |
| `AssessmentQuestion` | `assessment_questions` | id, assessment_id, question_type, question, option_a/b/c/d, correct_option, model_answer |
| `AssessmentViolation` | `assessment_violations` | id, attempt_id, violation_type, violation_level, recorded_at, details |
| `AssessmentSavedAnswers` | `assessment_saved_answers` | id, assessment_id, candidate_id, answers_json, saved_at; UC(assessment_id, candidate_id) |
| `Evidence` | `evidence` | id, candidate_id, skill_id, file_url, original_filename, content_type, size_bytes, checksum, status, reviewed_by, reviewed_at, share_token, created_at |
| `SavedListing` | `saved_listings` | id, candidate_id, apprenticeship_id; UC(candidate_id, apprenticeship_id) |
| `Notification` | `notifications` | id, user_id, title, message, is_read, created_at |
| `CompletionRecord` | `completion_records` | id, apprenticeship_id, candidate_id, employer_id, demonstrated_skills, evidence_references, record_hash, created_at |
| `AuditLog` | `audit_logs` | id, actor_id, action, entity_type, entity_id, details, created_at |

**Last model defined:** `AuditLog` (at the end of `app/models.py`). New viva models must be appended after it.

**Existing viva/interview models:** None. No `Viva`, `Interview`, `VivaSession`, or similar table exists.

---

### Q2. All schemas in `app/schemas.py` and last schema defined

Schemas (Pydantic v2 `BaseModel`):

- `RegisterRequest`, `LoginRequest`
- `ProfileUpdate`, `EmployerProfileUpdate`, `InstituteProfileUpdate`
- `SkillCreate`, `CandidateSkillCreate`
- `ApprenticeshipCreate`
- `ApplicationStatusUpdate`
- `AssessmentCreate`, `AssessmentAssign`, `AssessmentStart`, `AssessmentSaveAnswers`
- `AssessmentViolationReport`, `AssessmentSubmit`, `AssessmentReview`
- `EvidenceReview`
- `CompletionCreate`
- `AIDraftRequest`
- `UserOut`, `NotificationOut`

**Last schema defined:** `NotificationOut`. New viva schemas must be appended after it.

**Existing viva schemas:** None.

---

### Q3. All registered routers in `app/main.py`

Routers are imported as `from app.routers.<module> import router as <alias>_router` and included with `app.include_router(<alias>_router)` — **no prefix or tags are set at include time**; each router defines its own prefix and tags internally.

Registered routers (alias → assumed prefix from module name):

| Alias | Module | Internal prefix (from module) |
|---|---|---|
| `auth_router` | `app.auth.router` | `/auth` |
| `profiles_router` | `app.routers.profiles` | `/candidates`, `/employers` |
| `skills_router` | `app.routers.skills` | `/skills` |
| `certifications_router` | `app.routers.certifications` | `/certifications` |
| `apprenticeships_router` | `app.routers.apprenticeships` | `/apprenticeships` |
| `assessments_router` | `app.routers.assessments` | `/assessments` |
| `evidence_router` | `app.routers.evidence` | `/evidence` |
| `applications_router` | `app.routers.applications` | `/applications` |
| `saved_router` | `app.routers.saved` | `/saved` |
| `notifications_router` | `app.routers.notifications` | `/notifications` |
| `admin_router` | `app.routers.admin` | `/admin` |
| `analytics_router` | `app.routers.analytics` | `/analytics` |
| `completion_router` | `app.routers.completion` | `/completion` |
| `ai_router` | `app.routers.ai` | `/ai` |
| `resume_router` | `app.routers.resume_ats` | `/resume` |
| `requests_router` | `app.routers.requests` | `/requests` |

**Import/include pattern to replicate:**
```python
# In main.py imports section:
from app.routers.viva import router as viva_router
# In models import line:
from app.models import VivaSession, VivaMonitoringEvent, VivaReport  # noqa: F401
# At the end of include_router calls:
app.include_router(viva_router)
```

---

### Q4. Database base class

**File:** `app/database.py`  
**Base class:** `class Base(DeclarativeBase): pass`  
**Import path:** `from app.database import Base`  
All new models must subclass `Base` and import it from `app.database`.

---

### Q5. Config env vars

Env vars defined in `app/config.py`:

- `APP_ENV` (development/production)
- `DATABASE_URL`
- `SECRET_KEY`
- `ACCESS_TOKEN_EXPIRE_MINUTES` (default 1440)
- `ALLOWED_ORIGINS` (comma-separated)
- `ADMIN_EMAIL`, `ADMIN_PASSWORD`
- `GEMINI_API_KEY`
- `GEMINI_MODEL` (default: `"gemini-3.8-flash"`)
- `MAX_UPLOAD_MB` (default 25)
- `STORAGE_ROOT`
- `FIREBASE_SERVICE_ACCOUNT_PATH`, `FIREBASE_PROJECT_ID`
- `RATE_LIMIT_LOGIN`, `RATE_LIMIT_REGISTER`, `RATE_LIMIT_AI`

**No `SIGNALING_SECRET` or any WebSocket-specific env var exists.** A `VIVA_SIGNALING_SECRET` env var should be added to `config.py` for signing WebSocket tokens. 

**Gemini config:** `GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")` and `GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")`.

---

### Q6. Auth dependency signatures

```python
# File: app/auth/dependencies.py

def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Reads access_token HttpOnly cookie. Raises 401 if missing/expired."""

def require_roles(*roles):
    """Factory: returns a dependency that checks current_user.role is in roles. Raises 403."""
    def dependency(current_user: User = Depends(get_current_user)):
        ...
    return dependency

def require_candidate_or_return_empty(request: Request, db: Session = Depends(get_db)):
    """Like get_current_user but doesn't reject non-candidates. Returns user object."""
```

Usage in routers: `Depends(require_roles("employer"))` or `Depends(get_current_user)`.

---

### Q7. assessments.py import style (lines 1–80)

```python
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
)
from datetime import datetime

router = APIRouter(prefix="/assessments", tags=["Assessments"])
```

This is the exact import style to replicate for `app/routers/viva.py`. The router definition uses `prefix=` and `tags=` kwargs. WebSocket is imported from `fastapi` itself (`from fastapi import WebSocket, WebSocketDisconnect`).

---

### Q8. Existing viva/interview routers

**Neither `app/routers/viva.py` nor `app/routers/interviews.py` exists.** The routers directory contains only: `admin.py`, `ai.py`, `analytics.py`, `applications.py`, `apprenticeships.py`, `assessments.py`, `certifications.py`, `completion.py`, `evidence.py`, `notifications.py`, `profiles.py`, `requests.py`, `resume_ats.py`, `saved.py`, `skills.py`.

---

### Q9. requirements.txt packages

```
fastapi==0.115.12          ← includes WebSocket support natively
uvicorn[standard]==0.34.2  ← includes websockets library via [standard]
SQLAlchemy==2.0.40
psycopg[binary]==3.2.6
python-dotenv==1.1.0
python-jose[cryptography]==3.4.0
argon2-cffi==23.1.0
pydantic==2.11.3
pydantic-settings==2.8.1
python-multipart==0.0.20
email-validator==2.2.0
httpx==0.28.1
pytest==8.3.5
firebase-admin==6.5.0
sentence-transformers
pypdf
python-docx
```

**WebSocket support:** `uvicorn[standard]` pulls in `websockets` as a dependency. FastAPI has `WebSocket`, `WebSocketDisconnect` built-in. No additional WebSocket package is needed. No `simple-peer`, `mediasoup`, `aiortc`, or any media package is installed — WebRTC signaling is pure JSON messages over WebSocket, which works with the existing stack.

---

### Q10. Gemini env var and model

- **Env var name:** `GEMINI_API_KEY`  
- **Model used:** `GEMINI_MODEL` (default value `"gemini-3.8-flash"`)  
- Both accessed from `app.config` as `from app.config import GEMINI_API_KEY, GEMINI_MODEL`.

---

## SECTION 2 — FRONTEND FINDINGS

### Q11. All imports in ApprenticeBridgeApp.jsx (lines 1–135)

**React imports:**
```javascript
import React, { useState, useEffect, useMemo, useRef } from 'react';
```
Hooks used: `useState`, `useEffect`, `useMemo`, `useRef`

**Custom hook/context:**
```javascript
import { useAuth } from '@/lib/AuthContext';
```

**lucide-react icons (complete list from lines 3–17):**
`Briefcase, User, Shield, CheckCircle, AlertCircle, Award, FileText, Search, Filter, Plus, Check, X, ArrowRight, BookOpen, Clock, MapPin, Building, Sparkles, ChevronRight, BarChart2, Users, FileCheck, RefreshCw, Upload, Eye, Trash2, Edit, HelpCircle, Layers, CheckSquare, Zap, Lock, LogOut, Menu, Home, TrendingUp, FileSearch, Target, ArrowUpRight, UserPlus, ChevronDown, BadgeCheck, BookMarked, Fingerprint, Info, Star, GraduationCap, Bookmark, ChevronUp, Bot, ShieldAlert, Hash, Share, Download, ClipboardList`

**API imports:**
```javascript
import apiFetch, {
  apprenticeshipsApi, applicationsApi, evidenceApi, assessmentsApi,
  analyticsApi, adminApi, profilesApi, skillsApi, resumeApi, aiApi,
} from '@/lib/api';
```
`notificationsApi`, `savedApi` are defined in `api.js` but **not** imported here — they are unused at the top level. New `vivaApi` must be added both to `api.js` and to the import line here.

---

### Q12. `data` object shape and state setup (lines 134–400)

The `ApprenticeBridgeApp` function sets up the following state:

**User/auth state:**
- `currentUser` — `{ role, id, name, email, photo_url }`
- `activeTab` — string, starts as `'dashboard'`
- `showHome`, `authModal`, `mobileSidebarOpen`, `toast`

**Backend data state (all individual slices):**
- `apprenticeships[]`, `applications[]`, `myEvidence[]`, `assessments[]`
- `allSkills[]`, `candidateProfile`, `mySkills[]`
- `employerProfile`, `analytics`, `adminUsers[]`, `adminListings[]`, `auditLogs[]`
- `dataLoading` boolean

**Data fetching:** A `useEffect` keyed on `[currentUser.id, currentUser.role]` calls different API combinations depending on role. For `EMPLOYER` it calls:
```javascript
Promise.all([
  apprenticeshipsApi.list({ page_size: 50 }),
  analyticsApi.employer(),
  profilesApi.getEmployerProfile(),
  applicationsApi.forEmployer(),
  assessmentsApi.mine(),
  skillsApi.list(),
])
```

**The `data` object** passed to child components is built inline, not stored as state:
```javascript
const data = {
  apprenticeships,
  applications,
  evidence: myEvidence,
  assessments,
  candidateProfile,
  employerProfile,
  analytics,
  adminUsers,
  adminListings,
  auditLogs,
  candidates: candidateObject ? [candidateObject] : [],
  employers: [],
  allSkills,
};
```

The `VivaLiveDashboardView` component should receive `data`, `currentUser`, and `showToastMessage`. It will manage its own state internally (fetch from `/viva/*` endpoints directly) rather than relying on the `data` object, following the pattern of `CandidateAssignedAssessmentsView` which fetches independently.

**`onSaved` for assessments:**
```javascript
onSaved={() => {
  assessmentsApi.mine().then(r => {
    if (!r.error) setAssessments(Array.isArray(r) ? r : []);
  });
  showToastMessage('Assessment saved!');
}}
```

---

### Q13. Employer sidebar navigation (lines 400–700)

The employer sidebar is rendered at approximately **lines 686–693** (desktop) and **lines 752–759** (mobile drawer). Both use identical `SidebarNavItem` components. The pattern is:
```jsx
<SidebarNavItem 
  active={activeTab === 'tab-name'} 
  onClick={() => setActiveTab('tab-name')} 
  icon={<IconName className="w-4 h-4" />} 
  label="Label Text" 
/>
```

**Current employer tabs (desktop sidebar, lines 686–692):**
```
line 685: <SidebarNavItem ... 'dashboard' ... "Employer Dashboard" />
line 686: <SidebarNavItem ... 'my-listings' ... "Manage Listings" />
line 687: <SidebarNavItem ... 'applicants' ... "Applicant Pipeline" />
line 690: <SidebarNavItem ... 'completions' ... "Apprenticeship Completion" />
line 691: <SidebarNavItem ... 'employer-assessments' ... "Manage Assessments" />
line 691: <SidebarNavItem ... 'employer-profile' ... "Employer Profile" />  ← LAST
line 693: </>
```

**New tab insertion point (desktop):** After line 691 (after the `employer-profile` nav item, before `</>`), insert the Live Viva nav item. This is **after line 691, before line 693**.

**New tab insertion point (mobile drawer):** After line 757 (the `employer-profile` mobile nav item, before `</>`), insert the mobile Live Viva nav item.

---

### Q14. `lib/api.js` documentation

**`apiFetch(path, options = {})`:**
- Builds URL as `${BASE_URL}${path}` where `BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"`
- Sends `credentials: "include"` on all requests (HttpOnly cookie auth)
- Default timeout 8 seconds; override with `options.timeoutMs`
- Returns parsed JSON on success, `{ error, status }` on failure
- 401 → returns `{ error, status: 401 }`; 403 → returns clear permission message

**`assessmentsApi` methods:** `list`, `get`, `mine`, `myAttempts`, `myAssigned`, `create`, `update`, `delete`, `start`, `saveAnswers`, `reportViolation`, `submit`, `assign`, `unassign`, `reviewAttempt`, `evaluateAttempt` (60s timeout), `listingApplicants`

**Existing viva/interview methods:** None. `vivaApi` does not exist and must be created.

**120s timeout for AI endpoints:** Set via `timeoutMs: 120000` in the options object:
```javascript
apiFetch("/resume/analyze", { method: "POST", timeoutMs: 120000, body: ... })
```

**No WebSocket abstraction exists in api.js.** WebSocket connections must be made directly in components using `new WebSocket(url)` with the JWT or session cookie embedded as a query param.

---

### Q15. package.json — versions and media libraries

- **Next.js:** `^15.5.4`
- **React:** `^19.1.0`
- **WebRTC/media libraries:** None installed. No `simple-peer`, `peerjs`, `mediasoup`, `socket.io`, or media library.
- **Other notable deps:** `firebase ^10.14.1`, `lucide-react ^0.468.0`, `mammoth ^1.8.0` (Word parsing), `pdfjs-dist ^4.10.38`
- **Dev:** Tailwind CSS `^3.4.17`, PostCSS, Autoprefixer

**Consequence:** Browser-native WebRTC APIs (`RTCPeerConnection`, `getUserMedia`, `getDisplayMedia`) plus native `WebSocket` are the only available WebRTC tooling. No wrapper library will be added (YAGNI).

---

### Q16. Existing VivaInterface component

**No `components/VivaInterface.jsx` or any viva-related component file exists.** The `components/` directory contains only `ApprenticeBridgeApp.jsx`. All new viva UI must be added as new functions within that file, following the existing pattern where every view is a local function in the same file.

---

### Q17. `app/globals.css` — CSS framework

```css
@tailwind base;
@tailwind components;
@tailwind utilities;
```

Tailwind CSS utility-first framework. Reset is Tailwind's preflight (included in `@tailwind base`). Body font is Inter, background `#f4f7f5`, text `#1e293b`. All styling must use Tailwind utility classes, matching the existing green (`emerald-600`) and white branding.

---

### Q18. `tailwind.config.js` content paths

```javascript
content: [
  './app/**/*.{js,ts,jsx,tsx,mdx}',
  './components/**/*.{js,ts,jsx,tsx,mdx}',
]
```

New `.jsx` files in `components/` are automatically included in Tailwind's content scan. If viva code is added to `ApprenticeBridgeApp.jsx` (the same file), it needs no config change. If a separate `VivaInterface.jsx` is created under `components/`, it is also auto-included.

---

## SECTION 3 — ARCHITECTURE DECISIONS

### Q19. WebRTC signaling approach

FastAPI natively supports WebSocket via `from fastapi import WebSocket, WebSocketDisconnect`. The `uvicorn[standard]` package already installed provides the ASGI `websockets` backend. **No additional package is required.**

**Recommended signaling architecture:**

1. Create a `ConnectionManager` class in `app/routers/viva.py` that holds a `dict[str, WebSocket]` keyed by `room_id` (e.g., `str(viva_session_id)`).
2. The employer and candidate each connect to `ws://localhost:8000/viva/ws/{session_id}?token={jwt}` — the `token` is a short-lived JWT (or the existing session cookie) validated on upgrade.
3. The backend acts as a simple relay: when it receives a message `{type: "offer"|"answer"|"ice-candidate", payload: ...}` from one peer, it forwards it to the other peer in the same room.
4. No media data ever touches the server. All media (video, audio, screen share) flows peer-to-peer via WebRTC.
5. The frontend creates `RTCPeerConnection` and uses `new WebSocket(wsUrl)` to exchange SDP and ICE candidates through the FastAPI relay.

This approach is entirely self-contained in the existing stack with zero new packages.

---

### Q20. The `data` object shape

Confirmed from lines 332–348:
```javascript
const data = {
  apprenticeships,      // Apprenticeship[]
  applications,         // Application[]
  evidence: myEvidence, // Evidence[]
  assessments,          // Assessment[]
  candidateProfile,     // CandidateProfile | null
  employerProfile,      // EmployerProfile | null
  analytics,            // analytics object | null
  adminUsers,           // User[]
  adminListings,        // Apprenticeship[]
  auditLogs,            // AuditLog[]
  candidates: candidateObject ? [candidateObject] : [],  // CandidateObject[]
  employers: [],
  allSkills,            // Skill[]
}
```

The `VivaLiveDashboardView` component should **not** rely on `data` for viva-specific data. It should fetch `/viva/sessions` etc. internally using its own `useEffect`, mirroring how `CandidateAssignedAssessmentsView` manages its own fetches independently.

---

### Q21. `AssessmentCard` — `onSaved` and `showToastMessage` (around line 5438)

Both `onSaved` and `showToastMessage` are passed as explicit props:
```jsx
<AssessmentCard
  key={a.id}
  a={a}
  data={data}
  currentUser={currentUser}
  diffColor={diffColor}
  openEdit={openEdit}
  handleDelete={handleDelete}
  showToastMessage={showToastMessage}
  onSaved={onSaved}
/>
```
The `showToastMessage` function is defined at the top of `ApprenticeBridgeApp` and passed down through prop chains. All new view functions should accept `showToastMessage` as a prop if they need to show toasts.

---

### Q22. Where to insert employer sidebar tabs and content

**Desktop sidebar — INSERT AFTER LINE 691:**
```jsx
{/* Line 691 — existing last employer tab: */}
<SidebarNavItem active={activeTab === 'employer-profile'} onClick={() => setActiveTab('employer-profile')} icon={<Building className="w-4 h-4" />} label="Employer Profile" />
{/* INSERT HERE: */}
<SidebarNavItem active={activeTab === 'live-viva'} onClick={() => setActiveTab('live-viva')} icon={<Video className="w-4 h-4" />} label="Live Viva / Interviews" />
{/* Line 693: </> */}
```

**Mobile drawer — INSERT AFTER LINE 757:**
```jsx
{/* Line 757 — existing last mobile employer tab: */}
<SidebarNavItem active={activeTab === 'employer-profile'} onClick={() => { setActiveTab('employer-profile'); setMobileSidebarOpen(false); }} icon={<Building className="w-4 h-4" />} label="Employer Profile" />
{/* INSERT HERE: */}
<SidebarNavItem active={activeTab === 'live-viva'} onClick={() => { setActiveTab('live-viva'); setMobileSidebarOpen(false); }} icon={<Video className="w-4 h-4" />} label="Live Viva / Interviews" />
{/* Line 758: </> */}
```

**Tab content — INSERT AFTER LINE 984 (after the `employer-profile` block closes, before the `</>`):**
The `employer-profile` block ends at approximately line 984 (`/>`), and line 985 is `</>`. The new case goes between them:
```jsx
{/* INSERT BEFORE line 985 </> */}
{activeTab === 'live-viva' && (
  <VivaLiveDashboardView
    data={data}
    currentUser={currentUser}
    showToastMessage={showToastMessage}
  />
)}
```

---

### Q23. Exact import style from `app/routers/assessments.py` lines 1–50

```python
import json as _json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.auth.dependencies import require_roles, get_current_user
from app.database import get_db
from app.models import (
    User, Assessment, ...
)
from app.schemas import (
    AssessmentCreate, ...
)
from datetime import datetime

router = APIRouter(prefix="/assessments", tags=["Assessments"])
```

For the viva router:
```python
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session
from app.auth.dependencies import require_roles, get_current_user
from app.database import get_db
from app.models import (
    User, VivaShortlist, VivaSession, VivaMonitoringEvent, VivaReport,
    AssessmentAttempt, Application, Apprenticeship,
)
from app.schemas import (
    VivaShortlistCreate, VivaScheduleCreate, VivaReportCreate, VivaMonitoringEventCreate,
)
from datetime import datetime

router = APIRouter(prefix="/viva", tags=["Viva"])
```

---

## SECTION 4 — EXACT INSERTION POINTS SUMMARY

### New employer tab — DESKTOP SIDEBAR
- **File:** `components/ApprenticeBridgeApp.jsx`
- **Insert after line 691** (after the `employer-profile` SidebarNavItem, before `</>`)
- Icon to use: `Video` from lucide-react (must be added to the import on line 3)

### New employer tab — MOBILE DRAWER  
- **File:** `components/ApprenticeBridgeApp.jsx`
- **Insert after line 757** (after the mobile `employer-profile` SidebarNavItem, before `</>`)
- Same icon: `Video`

### New tab content case — EMPLOYER PORTAL VIEWS
- **File:** `components/ApprenticeBridgeApp.jsx`
- **Insert after line ~984** (after the `employer-profile` block, before the `</>` that closes the employer portal fragment at ~line 985)

### New candidate tab — MY INTERVIEWS
- **File:** `components/ApprenticeBridgeApp.jsx`
- **Insert after line 616** (after `assigned-assessments` SidebarNavItem in the CANDIDATE sidebar, before `evidence`) — alternatively after `applications` tab, depending on UX preference.
- Candidate tab content block: insert in the CANDIDATE PORTAL VIEWS section after `assigned-assessments` block (~line 870)

---

## SECTION 5 — EXACT IMPORT STYLE FOR NEW BACKEND ROUTER

### In `app/main.py`:

**Add to the models import line** (the `from app.models import ...` line, currently line 5):
```python
from app.models import ..., VivaShortlist, VivaSession, VivaMonitoringEvent, VivaReport  # noqa: F401
```

**Add import after `requests_router` import** (currently last import, ~line 19):
```python
from app.routers.viva import router as viva_router
```

**Add include_router at the end** (after `app.include_router(requests_router)`):
```python
app.include_router(viva_router)
```

---

## SECTION 6 — RECOMMENDED WebRTC SIGNALING APPROACH

**Stack:** FastAPI WebSocket + Browser-native `RTCPeerConnection` + no extra packages.

**Architecture:**

```
Employer Browser                  FastAPI /viva/ws/{id}              Candidate Browser
     |                                     |                                |
     |--- WS connect ---------------------->|                                |
     |                                     |<--- WS connect ----------------|
     |--- {type:"offer", sdp:...} -------->|--- relay to candidate -------->|
     |                                     |<--- {type:"answer", sdp:...} --|
     |<--- relay answer -------------------|                                |
     |--- {type:"ice", candidate:...} ---->|--- relay ICE candidate ------->|
     |                                     |<--- {type:"ice", ...} ---------|
     |<--- relay ICE candidate ------------|                                |
     |                                     |                                |
     |<======== WebRTC P2P established ========================================>|
     |   (audio, video, screen share flows directly peer-to-peer)
     |                                     |
     |--- {type:"monitoring_event",...} -->| (server records to DB only)
     |--- {type:"warning", level:N} ------>|--- relay to employer ----------|
```

**Token auth for WebSocket:** Pass the existing JWT (or a short-lived token) as a query param `?token=...` since HTTP cookies are not reliably sent on WebSocket upgrades across origins. The backend validates the token on `websocket.accept()`.

---

## SECTION 7 — GOTCHAS AND CONSTRAINTS

1. **Single JSX file:** All frontend components live in `components/ApprenticeBridgeApp.jsx` (6386 lines). New view functions (`VivaLiveDashboardView`, `VivaInterviewRoomView`, `CandidateVivaView`) must be added as plain functions in the same file. There are no separate component files.

2. **No WebRTC library:** The project has zero media/WebRTC libraries. All WebRTC code uses browser-native APIs: `RTCPeerConnection`, `navigator.mediaDevices.getUserMedia()`, `navigator.mediaDevices.getDisplayMedia()`. This is intentional (YAGNI).

3. **No WebSocket auth via cookie:** Browser WebSocket API does not send HttpOnly cookies cross-origin during upgrade on some configurations. Use a short-lived signed token (HMAC-SHA256 of `{user_id}:{session_id}:{exp}`) passed as a query param. Add `VIVA_SIGNALING_SECRET` to `app/config.py`.

4. **React 19 + Next.js 15:** The `'use client'` directive is at the top of `ApprenticeBridgeApp.jsx`. All WebRTC and WebSocket code runs in the browser only. No server components for viva. `useRef` for media streams is already imported.

5. **uvicorn WebSocket under Windows:** `uvicorn[standard]` uses `websockets` library, not `wsproto`. This is already installed via the `[standard]` extra. No extra config needed.

6. **Tailwind content scan:** New functions in `ApprenticeBridgeApp.jsx` are auto-scanned. If a separate `VivaInterface.jsx` is created under `components/`, it is also auto-included (content path covers `./components/**/*.{js,ts,jsx,tsx,mdx}`).

7. **`data` object for employers:** The employer `useEffect` does NOT fetch viva sessions. The `VivaLiveDashboardView` must fetch `/viva/sessions` etc. independently using its own `useEffect`, like `CandidateAssignedAssessmentsView`.

8. **Round 1 gate:** Shortlisting for Round 2 must check that the candidate has an `AssessmentAttempt` with a passing score for the linked assessment. The `/viva/shortlist` endpoint must enforce this. The `employer_verdict` field on `AssessmentAttempt` (`"approved"`) is the gate.

9. **No video/audio storage:** Per the spec, video/audio must not be retained. Only monitoring events (timestamps, event type, coordinates) are stored. The `VivaMonitoringEvent` model stores metadata, not media.

10. **Lucide-react icon gap:** The existing import list (line 3) does not include `Video`, `VideoOff`, `Mic`, `MicOff`, `Monitor`, `MonitorOff`, `PhoneOff`, `Radio` or other camera/communication icons. These must be added to the lucide-react import line.

11. **MediaPipe / face detection:** MediaPipe Face Landmarker runs entirely in the browser via WASM. It is loaded from a CDN URL (`@mediapipe/tasks-vision`) or the npm package. Since no npm library is installed and MediaPipe's npm bundle is large, the recommended approach is to load the `@mediapipe/tasks-vision` WASM files from CDN using a dynamic `import()` inside the viva component. This avoids adding a build dependency.

12. **GEMINI_MODEL default value is `"gemini-3.8-flash"`** — note the unusual model name. If viva report generation uses Gemini, use this same config key rather than hardcoding a model name.

13. **Assessment shortlist gate:** The `AssessmentAttempt.employer_verdict` field stores `"approved"` or `"rejected"`. Shortlisting should only be available for candidates where `employer_verdict = "approved"` or score ≥ threshold. The backend must join `AssessmentAttempt` and validate this before creating a `VivaShortlist` record.

14. **CORS:** WebSocket connections must come from an allowed origin. The existing `ALLOWED_ORIGINS` in config covers `localhost:3000–3002`. No change needed for local dev.
