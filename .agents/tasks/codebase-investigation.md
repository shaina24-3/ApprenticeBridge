# ApprenticeBridge Codebase Investigation Report

## Executive Summary

The AI-Powered Smart Assessment and Anti-Cheating System requested in the task is **already substantially implemented** in this codebase. The backend has complete models, schemas, and router endpoints for private assessments, assignment, violation tracking, anti-cheat submission, employer review, and AI question generation. The frontend has the sidebar navigation items, API client methods, and view components for the full assessment lifecycle. The gap is in the **frontend view implementations** — several views exist as component references in `ApprenticeBridgeApp.jsx` but their full JSX bodies (the actual UI) are defined later in that same file and have varying levels of completeness regarding the new anti-cheat and assigned-assessment features.

---

## 1. Backend — Database Models (`app/models.py`)

### All Models

| Model | Table | Key Fields |
|-------|-------|-----------|
| `User` | `users` | id, name, email, password_hash, role (candidate/employer/admin), is_active, photo_url, created_at |
| `CandidateProfile` | `candidate_profiles` | user_id (FK→users), education, interests, experience, trades, location, resume_url |
| `EmployerProfile` | `employer_profiles` | user_id (FK→users), company_name, description, location, website |
| `InstituteProfile` | `institute_profiles` | user_id (FK→users), institute_name, description — **present in DB but not exposed in UI** |
| `Skill` | `skills` | id, name, category, trade, skill_type |
| `CandidateSkill` | `candidate_skills` | candidate_id (FK→candidate_profiles), skill_id (FK→skills), level, source, score, verified, verified_at |
| `Certification` | `certifications` | id, name, description |
| `CandidateCertification` | `candidate_certifications` | candidate_id, certification_id, verified |
| `Apprenticeship` | `apprenticeships` | employer_id (FK→users), title, description, category, location, work_mode, education_requirement, interest_keywords, experience_requirement, status (draft/published/deactivated) |
| `ApprenticeshipSkill` | `apprenticeship_skills` | apprenticeship_id, skill_id, required_level, mandatory |
| `ApprenticeshipCertification` | `apprenticeship_certifications` | apprenticeship_id, certification_id, mandatory |
| `Application` | `applications` | apprenticeship_id, candidate_id, status, match_score |
| **`Assessment`** | `assessments` | skill_id, title, description, difficulty, status, created_by, **is_private**, **listing_id** (FK→apprenticeships), **duration_minutes**, **max_attempts** |
| **`AssessmentAssignment`** | `assessment_assignments` | assessment_id, candidate_id, assigned_by, deadline, **extra_attempts** — unique(assessment_id, candidate_id) |
| **`AssessmentAttempt`** | `assessment_attempts` | assessment_id, candidate_id, **attempt_number**, **started_at**, completed_at, **time_taken_seconds**, score, level, **violation_count**, **is_flagged**, **flagged_reason**, **auto_submitted**, **answers_json**, **employer_reviewed**, **employer_verdict** |
| **`AssessmentQuestion`** | `assessment_questions` | assessment_id, **question_type** (mcq/short/theory), question, option_a–d, correct_option, **model_answer** |
| **`AssessmentViolation`** | `assessment_violations` | attempt_id (FK→assessment_attempts), **violation_type**, **violation_level**, recorded_at, details |
| **`AssessmentSavedAnswers`** | `assessment_saved_answers` | assessment_id, candidate_id, **answers_json**, saved_at — unique(assessment_id, candidate_id) — periodic save for crash recovery |
| `Evidence` | `evidence` | candidate_id, skill_id, file_url, original_filename, content_type, size_bytes, checksum, status, reviewed_by, share_token |
| `SavedListing` | `saved_listings` | candidate_id, apprenticeship_id |
| `Notification` | `notifications` | user_id, title, message, is_read, created_at |
| `CompletionRecord` | `completion_records` | apprenticeship_id, candidate_id, employer_id, demonstrated_skills, record_hash |
| `AuditLog` | `audit_logs` | actor_id, action, entity_type, entity_id, details, created_at |

**Assessment tables already implement** all PRD requirements: private/public flag, employer ownership, listing association, assigned candidate IDs (via AssessmentAssignment), multi-question multi-type, attempt history, violation history, saved answers for crash recovery, employer review status.

---

## 2. Backend — Pydantic Schemas (`app/schemas.py`)

| Schema | Purpose |
|--------|---------|
| `RegisterRequest` | name, email, password, role |
| `LoginRequest` | email, password |
| `ProfileUpdate` | Candidate profile fields |
| `EmployerProfileUpdate` | Employer/company profile fields |
| `InstituteProfileUpdate` | Institute name, description, location |
| `SkillCreate` | name, category, trade, skill_type |
| `CandidateSkillCreate` | skill_id, level |
| `ApprenticeshipCreate` | Full listing fields including required_skills and mandatory_certifications |
| `ApplicationStatusUpdate` | status |
| **`AssessmentCreate`** | skill_id, title, description, difficulty, status, questions list, **is_private**, **listing_id**, **duration_minutes**, **max_attempts** |
| **`AssessmentAssign`** | candidate_ids list, deadline |
| **`AssessmentStart`** | Empty — signals candidate confirmed start modal |
| **`AssessmentSaveAnswers`** | answers dict (question_id → answer), attempt_id |
| **`AssessmentViolationReport`** | attempt_id, violation_type, violation_level, details |
| **`AssessmentSubmit`** | answers dict, attempt_id, auto_submitted, violation_count, time_taken_seconds |
| **`AssessmentReview`** | verdict (approved/rejected), grant_extra_attempt |
| `EvidenceReview` | status |
| `CompletionCreate` | application_id, demonstrated_skill_ids, evidence_ids |
| `AIDraftRequest` | skill_id, trade, count |
| `UserOut` | id, name, email, role, is_active |
| `NotificationOut` | id, title, message, is_read, created_at |

---

## 3. Backend — Routers and API Endpoints

### `app/auth/router.py` — prefix `/auth`

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| POST | `/auth/register` | None | Email/password registration (candidate or employer only) |
| POST | `/auth/login` | None | Email/password login → sets HttpOnly JWT cookie |
| POST | `/auth/logout` | None | Clears the cookie |
| GET | `/auth/me` | Cookie | Returns current user |
| POST | `/auth/google` | None | Firebase ID token → creates/finds user, sets cookie |

### `app/routers/assessments.py` — prefix `/assessments`

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| POST | `/assessments` | employer/admin | Create assessment (with questions, is_private, duration, max_attempts) |
| GET | `/assessments` | None | List public (is_private=False, status=approved) assessments |
| GET | `/assessments/employer/mine` | employer/admin | Employer's own assessments with full candidate monitoring data |
| GET | `/assessments/assigned/me` | any | Candidate's assigned private assessments with saved answers |
| POST | `/assessments/{id}/start` | candidate | Confirm start → creates attempt row, returns duration + saved answers |
| POST | `/assessments/{id}/save-answers` | candidate | Upsert periodic answer save (crash recovery) |
| POST | `/assessments/{id}/violation` | candidate | Report tab-switch/blur/fullscreen violation — auto-flags at level 3 |
| POST | `/assessments/{id}/assign` | employer/admin | Assign private assessment to candidate list |
| DELETE | `/assessments/{id}/assign/{candidate_id}` | employer/admin | Remove assignment |
| PATCH | `/assessments/{id}/attempts/{attempt_id}/review` | employer/admin | Review flagged attempt: approve/reject + grant extra attempt |
| GET | `/assessments/listing/{listing_id}/applicants` | employer/admin | Candidates who applied to a listing (for assignment dropdown) |
| GET | `/assessments/my-attempts` | any | Candidate's attempt history grouped by assessment |
| GET | `/assessments/{id}` | any (private: ownership check) | Get single assessment with questions |
| PUT | `/assessments/{id}` | employer/admin | Update assessment and replace all questions |
| DELETE | `/assessments/{id}` | employer/admin | Delete assessment |
| POST | `/assessments/{id}/submit` | candidate | Submit answers → scores MCQ, marks other_answered, updates/creates attempt |

### `app/routers/ai.py` — prefix `/ai`

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| POST | `/ai/assessment-draft` | admin | Generate DRAFT questions (deterministic fallback) |
| POST | `/ai/assessment-draft/save` | admin | Save a DRAFT assessment to DB |
| PATCH | `/ai/assessments/{id}/approve` | admin | Approve a DRAFT assessment |
| GET | `/ai/candidate-summary` | candidate | Return verified skill summary (structured, never invented) |
| POST | `/ai/generate-questions` | employer/admin | Server-side Gemini question generation with deterministic fallback |
| POST | `/ai/generate-skill-summary` | candidate | Server-side Gemini skill summary |

### Other Routers

| Router | Prefix | Key Endpoints |
|--------|--------|---------------|
| `profiles.py` | `/candidates`, `/employers`, `/profile` | GET/PUT candidate/employer profile, POST photo upload |
| `skills.py` | `/skills` | List skills, add/remove candidate skill, add by name |
| `apprenticeships.py` | `/apprenticeships` | CRUD listings, paginated list, match score |
| `applications.py` | `/applications` | Apply, list mine, employer view, update status |
| `evidence.py` | `/evidence` | Upload, mine, share token, review |
| `notifications.py` | `/notifications` | List, mark read |
| `saved.py` | `/saved` | Save/unsave listing |
| `admin.py` | `/admin` | Users list, deactivate user/listing, audit logs |
| `analytics.py` | `/analytics` | Candidate/employer/admin stats, candidate assessment performance |
| `completion.py` | `/completions` | Record apprenticeship completion |
| `resume_ats.py` | `/resume` | Semantic ATS resume analysis |
| `requests.py` | `/requests` | (exists but not read in full) |
| `certifications.py` | `/certifications` | Certification CRUD |

---

## 4. Backend — Database Config (`app/database.py`, `app/config.py`)

- **Database**: PostgreSQL via `psycopg` (psycopg3), SQLAlchemy 2.0 ORM
- **Connection**: `DATABASE_URL` from `.env` — currently set to `postgresql+psycopg://apprenticebridge_user:ChooseYourOwnStrongPassword@localhost:5432/apprenticebridge`
- **Pool**: size=10, max_overflow=20, recycle=1800s, timeout=30s, 30s server-side statement timeout
- **Tables**: Auto-created on startup via `Base.metadata.create_all(bind=engine)`
- **Session pattern**: `get_db()` dependency yields a session, closes in finally block

---

## 5. Backend — Main App (`app/main.py`)

- **Framework**: FastAPI 0.115.12, uvicorn
- **CORS**: `ALLOWED_ORIGINS` from env — defaults include `localhost:3000`, `3001`, `3002`; methods/headers permissive
- **Static files**: `app.mount("/storage", StaticFiles(directory=STORAGE_ROOT))` — serves uploaded files at `/storage/...`
- **Health endpoints**: `GET /health` and `GET /health/ready`
- **Routers registered**: All 16 routers listed above, in order: auth, profiles, skills, certifications, apprenticeships, assessments, evidence, applications, saved, notifications, admin, analytics, completion, ai, resume_ats, requests

---

## 6. Backend — Services (`app/services/`)

| File | Purpose |
|------|---------|
| `matching_service.py` | Deterministic weighted scoring (skill 50%, semantic 20%, education 10%, interest 10%, location 5%, experience 5%). Uses `sentence-transformers` `all-MiniLM-L6-v2` for semantic match. Verified skills carry higher confidence than self-declared. Never makes hiring decisions. |
| `ats_model.py` | Singleton loader for the sentence-transformers model (lazy load, cached) |
| `file_service.py` | File upload utilities — stores files under `STORAGE_ROOT`, returns relative URL |

**AI services**: Gemini is called server-side only via `httpx` in `app/routers/ai.py`. The API key (`GEMINI_API_KEY`) is in the backend `.env` and is never exposed to the client. The `generate-questions` endpoint uses `gemini-2.0-flash` with a full topic-aware deterministic fallback that handles Python, JavaScript, React, SQL, Java, C++, Machine Learning, Web Development with pre-built question templates.

---

## 7. Backend — Authentication (`app/auth/`)

- **Mechanism**: JWT (HS256) stored as an **HttpOnly, SameSite=lax cookie** named `access_token`
- **Password hashing**: Argon2 (`argon2-cffi`)
- **JWT library**: `python-jose`
- **Token expiry**: `ACCESS_TOKEN_EXPIRE_MINUTES` (default 1440 = 24 hours)
- **Google OAuth**: Firebase Admin SDK verifies `id_token` from frontend; dev fallback decodes JWT without signature verification (only in `APP_ENV=development`)
- **User roles**: `candidate`, `employer`, `admin` (registration only allows candidate/employer; admin is seeded via `create_admin.py`)
- **Role checks**: `require_roles(*roles)` dependency factory in `app/auth/dependencies.py` returns 403 on role mismatch; `get_current_user` returns 401 on missing/expired cookie
- **Training Institute**: `InstituteProfile` model and `InstituteProfileUpdate` schema exist, but registration is blocked (only `candidate` and `employer` in `ALLOWED_ROLES`). Training institute accounts fall through to the CANDIDATE portal in the frontend.

---

## 8. Frontend — Main Component (`components/ApprenticeBridgeApp.jsx`)

The entire application is a **single-file SPA** rendered under Next.js. All views are defined as function components within this one large file (or imported inline).

### Navigation Structure

**Candidate Portal** tabs (via `setActiveTab`):
- `dashboard` → `CandidateDashboardView`
- `apprenticeships` → `CandidateApprenticeshipsView`
- `assessments` → `CandidateAssessmentsView` (public skill assessments)
- **`assigned-assessments`** → `CandidateAssignedAssessmentsView` ← New PRD feature
- `evidence` → `CandidateEvidenceView`
- `applications` → `CandidateApplicationsView`
- `analytics` → `CandidateAnalyticsView`
- `ats-analyzer` → `ATSResumeAnalyzerView`
- `skill-passport` → `SkillPassportView`
- `profile` → `CandidateProfileView`

**Employer Portal** tabs:
- `dashboard` → `EmployerDashboardView`
- `my-listings` → `EmployerListingsView`
- `applicants` → `EmployerApplicantsView`
- `completions` → `EmployerCompletionsView`
- **`employer-assessments`** → `EmployerAssessmentsView` ← Full assessment management
- `employer-profile` → `EmployerProfileView`

**Admin Portal** tabs:
- `dashboard` → `AdminDashboardView`
- `users` → `AdminUsersView`
- `verification-mod` → `AdminVerificationModView`
- `ai-questions` → `AdminAiQuestionsView`
- `audit-logs` → `AdminAuditLogsView`

### Routing/Navigation

No Next.js router used for tab switching — all navigation is state-based (`activeTab` useState). The URL only changes for `/auth/signin` and `/auth/signup` redirects (which redirect back to `/?modal=signin`).

### State Management

- Authentication state: `AuthContext` (cookie-based, checks `/auth/me` on mount)
- Application data: individual `useState` slices per data type (`apprenticeships`, `applications`, `assessments`, etc.)
- Match scores: `matchScores` map with per-listing loading state
- Assessment taking: `activeAssessment`, `answers`, `assessmentResult` useState

---

## 9. Frontend — Auth (`lib/AuthContext.jsx`, `lib/firebase.js`)

- **AuthContext**: Calls `authApi.me()` on mount (5s timeout fallback); exposes `user`, `loading`, `login`, `register`, `logout`, `loginWithGoogle`
- **Google OAuth**: Uses Firebase `signInWithPopup` → gets `id_token` → sends to backend `/auth/google`
- **Firebase config**: All `NEXT_PUBLIC_FIREBASE_*` vars set in `.env.local` (project `apprenticebridge-dc305`)
- **Session**: Backend sets HttpOnly cookie; frontend never stores the JWT
- **Role mapping**: Backend roles `candidate`→`CANDIDATE`, `employer`→`EMPLOYER`, `admin`→`ADMIN`, anything else→`CANDIDATE`

---

## 10. Frontend — API Layer (`lib/api.js`)

Central fetch wrapper with:
- 8-second default timeout (AI endpoints use 120s)
- `credentials: "include"` on every request
- Structured error returns `{ error: message, status: N }` (never throws)

**Assessment API methods already present**:
```javascript
assessmentsApi.list()         // GET /assessments (public)
assessmentsApi.get(id)        // GET /assessments/{id}
assessmentsApi.mine()         // GET /assessments/employer/mine
assessmentsApi.myAttempts()   // GET /assessments/my-attempts
assessmentsApi.myAssigned()   // GET /assessments/assigned/me
assessmentsApi.create(data)
assessmentsApi.update(id, data)
assessmentsApi.delete(id)
assessmentsApi.start(id)      // POST /assessments/{id}/start
assessmentsApi.saveAnswers(id, answers, attemptId)
assessmentsApi.reportViolation(id, attemptId, type, level, details)
assessmentsApi.submit(id, answers, attemptId, autoSubmitted, violationCount, timeTakenSeconds)
assessmentsApi.assign(id, candidateIds, deadline)
assessmentsApi.unassign(id, candidateId)
assessmentsApi.reviewAttempt(id, attemptId, verdict, grantExtra)
assessmentsApi.listingApplicants(listingId)
```

**AI API methods**:
```javascript
aiApi.generateQuestions(skillName, difficulty, mcqCount, shortCount, theoryCount, title, description)
aiApi.generateSkillSummary(candidateName, education, verifiedSkills)
```

---

## 11. Frontend — Pages

- **`app/page.jsx`**: Root page — checks backend health (`/health`), renders `ApprenticeBridgeApp` with auth state; shows backend-down error with startup instructions
- **`app/layout.jsx`**: Wraps everything in `<AuthProvider>`, sets metadata
- **`app/auth/signin/page.jsx`**: Immediately redirects to `/?modal=signin`
- **`app/auth/signup/page.jsx`**: (assumed similar) Redirects to `/?modal=signup`

---

## 12. Existing Assessment Functionality — What Already Works

### Backend (fully implemented)
1. **Assessment creation**: Employer/admin creates assessment with MCQ/short/theory questions, sets `is_private`, `duration_minutes`, `max_attempts`, optional `listing_id`
2. **Private assessment assignment**: `POST /assessments/{id}/assign` assigns candidates by ID list; enforced server-side
3. **Access control**: `GET /assessments/{id}` checks assignment for private assessments; unassigned candidates get 403
4. **Attempt lifecycle**: `POST /start` creates attempt row with `started_at`; `POST /submit` finalizes it with score and level
5. **Anti-cheat violation recording**: `POST /violation` records per-violation type/level, increments `violation_count`, auto-flags at level ≥ 3
6. **Periodic answer save**: `POST /save-answers` upserts `assessment_saved_answers`; returned on `start` and `assigned/me` for crash recovery
7. **Scoring**: MCQs scored exactly (correct_option match); short/theory questions count answered-vs-total; level assigned by score threshold (≥85 advanced, ≥70 intermediate, ≥50 beginner)
8. **Public assessment skill verification**: After submitting a public assessment, `CandidateSkill` is auto-verified if score ≥ 50
9. **Attempt limits**: `max_attempts + extra_attempts` enforced on `start` and `submit`
10. **Employer monitoring dashboard**: `GET /assessments/employer/mine` returns all candidates, scores, attempt history, violations, flags, review status
11. **Employer review**: `PATCH /assessments/{id}/attempts/{attempt_id}/review` sets verdict and grants extra attempt
12. **AI question generation**: `POST /ai/generate-questions` — Gemini (server-side) with deterministic fallback

### Frontend (partially implemented)
- Sidebar nav includes `assigned-assessments` and `employer-assessments` tabs
- `CandidateAssignedAssessmentsView` component is referenced — needs full JSX with anti-cheat instructions, fullscreen request, timer, violation warnings
- `EmployerAssessmentsView` component is referenced — needs full JSX with monitoring dashboard, review panel, assign modal
- `CandidateAssessmentsView` handles public assessments — needs anti-cheat enhancements (fullscreen, violation detection, timer, auto-submit)
- Assessment taking state (`activeAssessment`, `answers`, `assessmentResult`) exists but `handleScoreAssessment` uses the old submit method without `attempt_id`, `violation_count`, or `time_taken_seconds`

---

## 13. Anti-Cheating System — Current State

### Backend: **Fully implemented**
- `AssessmentViolation` model records every violation with type, level, timestamp
- `AssessmentAttempt` tracks `violation_count`, `is_flagged`, `flagged_reason`, `auto_submitted`
- `POST /assessments/{id}/violation` accepts `violation_type` (tab_switch/blur/fullscreen_exit), `violation_level` (1/2/3), returns `must_auto_submit: true` when level ≥ 3
- `POST /assessments/{id}/submit` accepts `auto_submitted` and `violation_count` flags

### Frontend: **Not yet implemented**
The browser-side anti-cheat event listeners (`visibilitychange`, `blur`, `fullscreenchange`) do not yet exist in `ApprenticeBridgeApp.jsx`. The violation reporting flow, warning modals, timer countdown, and auto-submit trigger need to be added to the assessment-taking UI.

---

## 14. AI Integrations — Current State

| Integration | Status | Details |
|-------------|--------|---------|
| **Gemini question generation** | Implemented | `POST /ai/generate-questions` — tries Gemini API, falls back to topic-aware templates. Supports MCQ/short/theory, any count. Requires `GEMINI_API_KEY` in `.env` |
| **Gemini skill summary** | Implemented | `POST /ai/generate-skill-summary` — 2-sentence summary from verified skills only |
| **Short/theory answer scoring** | Partial | Backend counts short/theory answers as "answered" (binary), not AI-scored by content. Full AI scoring (Gemini grading) is **not yet implemented** |
| **Semantic matching** | Implemented | `all-MiniLM-L6-v2` sentence-transformers for profile-to-role fit in matching service |
| **ATS resume analysis** | Implemented | `POST /resume/analyze` uses sentence-transformers for keyword/semantic gap analysis |

**Gap**: The PRD requires AI to evaluate short and long answers by content (not just presence). The backend currently awards a point for any non-empty answer regardless of quality. AI-based grading using Gemini for short/theory answers needs to be added to the submit endpoint or as a post-submit evaluation step.

---

## 15. User Roles and Portal Views

| Role | Portal | Tabs/Views |
|------|--------|-----------|
| `candidate` | Candidate Portal | Dashboard, Find Apprenticeships, Skill Assessments (public), **My Assigned Assessments** (private), Evidence Locker, My Applications, Performance Analytics, ATS Resume Analyzer, Skill Passport, Candidate Profile |
| `employer` | Employer Portal | Dashboard, Manage Listings, Applicant Pipeline, Apprenticeship Completion, **Manage Assessments** (create/assign/monitor), Employer Profile |
| `admin` | Admin Portal | Platform Overview, User Management, Evidence Approvals, AI Questions (Drafts), Audit Logs |
| `training_institute` | Candidate Portal | Falls through to candidate view (read-only); no dedicated portal, model exists but registration is blocked |

**Note**: The training_institute portal was explicitly removed from the UI. The model and schema still exist in the backend but are not accessible through registration.

---

## 16. Assessment-Related Database Tables Summary

| Table | Schema Status | Data Populated |
|-------|--------------|----------------|
| `assessments` | ✅ Complete with is_private, duration_minutes, max_attempts, listing_id | Depends on seed data |
| `assessment_assignments` | ✅ Complete with extra_attempts, deadline | Empty until employers assign |
| `assessment_attempts` | ✅ Complete with violation_count, is_flagged, auto_submitted, answers_json, employer_reviewed, employer_verdict | Created per attempt |
| `assessment_questions` | ✅ Complete with question_type (mcq/short/theory), model_answer | Populated on assessment creation |
| `assessment_violations` | ✅ Complete with violation_type, violation_level, recorded_at | Created per browser violation event |
| `assessment_saved_answers` | ✅ Complete with upsert constraint | Updated periodically during assessment |

---

## Conclusions and Gap Analysis

### What is complete
1. All database models and schemas — nothing needs to be added to `models.py` or `schemas.py`
2. All backend API endpoints — the full assessment/violation/assignment/review lifecycle is wired
3. Frontend API client (`lib/api.js`) — all assessment API methods exist
4. Navigation sidebar — both `assigned-assessments` and `employer-assessments` tab entries exist
5. AI question generation — Gemini + deterministic fallback, employer/admin access
6. Access control — private assessments are protected server-side

### What is missing / incomplete

**Frontend — highest priority**:
1. **`CandidateAssignedAssessmentsView`** component — the JSX body needs to be fully implemented with: assigned assessment list, instructions modal, fullscreen request, countdown timer, violation detection (tab switch / blur / fullscreen exit), warning popups at levels 1/2/3, auto-submit on level 3, periodic save, attempt history, score display
2. **`EmployerAssessmentsView`** component — needs: assessment creation form with AI question generation (calling `/ai/generate-questions`), private toggle, listing association, candidate assignment panel (using `/listing/{id}/applicants`), monitoring dashboard showing all assigned candidates with scores/violations/flags, review panel for flagged attempts
3. **Anti-cheat event listeners** in the assessment-taking UI — `visibilitychange`, `blur` on window, `fullscreenchange` — currently absent
4. **Timer implementation** — countdown from `duration_minutes * 60`, auto-submit on expiry, server-side `started_at` already set by `/start`
5. **Assessment start flow** — currently `handleScoreAssessment` calls `assessmentsApi.submit()` without first calling `assessmentsApi.start()`; the proper flow must call `start` → show instructions modal → begin timer → submit with `attempt_id`

**Backend — one gap**:
6. **AI-graded short/theory answers** — the submit endpoint awards a point for any non-empty answer. For the PRD's "AI-based automatic evaluation" of short and theory answers, the submit endpoint or a post-submit job should call Gemini to compare the answer against `model_answer` and assign a partial score (0.0–1.0) instead of binary present/absent

### Recommendations

1. The largest implementation effort is the **assessment-taking UI** in `ApprenticeBridgeApp.jsx`. This component needs fullscreen management, event listeners, a countdown timer hook, and three levels of violation modals — all wired to the existing backend endpoints.
2. Keep `handleScoreAssessment` for public assessments but add a parallel `handlePrivateAssessmentSubmit` path that uses the full start→save→violation→submit lifecycle for private/assigned assessments.
3. For AI answer scoring: add a `POST /assessments/{id}/evaluate` endpoint that takes `attempt_id` and calls Gemini to score short/theory answers against their `model_answer`. Call it immediately after submit; display a "Evaluation in progress" state until the score is updated.
4. The `migrate_anticheat.py` script already ran the ALTER TABLE migrations for `duration_minutes`, `max_attempts`, and the two new tables. The database schema is current.
5. Do not change `app/models.py`, `app/schemas.py`, or the existing API endpoints — they are complete and correct.

---

## File Index (files read during investigation)

**Backend**:
- `app/models.py` — all 20 models
- `app/schemas.py` — all 20 schemas
- `app/main.py` — router registrations, CORS, startup
- `app/database.py` — PostgreSQL + SQLAlchemy setup
- `app/config.py` — all env vars including GEMINI_API_KEY, GEMINI_MODEL
- `app/auth/security.py` — Argon2 + JWT
- `app/auth/dependencies.py` — `get_current_user`, `require_roles`
- `app/auth/router.py` — email/password + Google OAuth
- `app/routers/assessments.py` — full assessment lifecycle (758+ lines)
- `app/routers/ai.py` — Gemini question generation + deterministic fallback (627+ lines)
- `app/routers/analytics.py` — candidate/employer/admin stats
- `app/routers/applications.py` — apply, mine, employer view
- `app/routers/admin.py` — user management, audit logs
- `app/routers/skills.py` — skill catalog, candidate skills
- `app/routers/apprenticeships.py` — listings CRUD
- `app/services/matching_service.py` — weighted skill matching
- `requirements.txt` — FastAPI, SQLAlchemy, psycopg3, argon2, jose, httpx, sentence-transformers
- `.env` — DATABASE_URL, SECRET_KEY, GEMINI_API_KEY, FIREBASE_PROJECT_ID
- `migrate_anticheat.py` — schema migration script (already run)

**Frontend**:
- `components/ApprenticeBridgeApp.jsx` — full SPA (1200+ lines read)
- `lib/api.js` — full API client
- `lib/AuthContext.jsx` — session management
- `app/page.jsx` — root page with backend health check
- `app/layout.jsx` — AuthProvider wrapper
- `app/auth/signin/page.jsx` — redirect to `/?modal=signin`
- `.env.local` — Firebase config, API URL
- `package.json` — Next.js 15, React 19, Firebase 10, lucide-react, tailwindcss
