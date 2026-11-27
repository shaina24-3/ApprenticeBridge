from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, ConfigDict

class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: str

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    education: str | None = None
    interests: str | None = None
    experience: str | None = None
    trades: str | None = None
    location: str | None = None

class EmployerProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    company_name: str = Field(min_length=2, max_length=200)
    description: str | None = None
    location: str | None = None
    website: str | None = None

class InstituteProfileUpdate(BaseModel):
    institute_name: str = Field(min_length=2, max_length=200)
    description: str | None = None
    location: str | None = None

class SkillCreate(BaseModel):
    name: str
    category: str | None = None
    trade: str | None = None
    skill_type: str = "skill"

class CandidateSkillCreate(BaseModel):
    skill_id: int
    level: str

class ApprenticeshipCreate(BaseModel):
    title: str
    description: str
    category: str | None = None
    location: str | None = None
    work_mode: str | None = None
    education_requirement: str | None = None
    interest_keywords: str | None = None
    experience_requirement: str | None = None
    status: str = "draft"
    required_skills: list[dict] = Field(default_factory=list)
    mandatory_certifications: list[int] = Field(default_factory=list)

class ApplicationStatusUpdate(BaseModel):
    status: str

class AssessmentCreate(BaseModel):
    skill_id: int
    title: str
    description: str | None = None
    difficulty: str = "medium"
    status: str = "approved"
    questions: list[dict] = Field(default_factory=list)
    is_private: bool = False
    listing_id: int | None = None
    duration_minutes: int = Field(default=30, ge=5, le=180)
    max_attempts: int = Field(default=3, ge=1, le=5)

class AssessmentAssign(BaseModel):
    candidate_ids: list[int]
    deadline: datetime | None = None

class AssessmentStart(BaseModel):
    """Candidate confirms they are starting — returns attempt_id + saved answers."""
    pass

class AssessmentSaveAnswers(BaseModel):
    answers: dict[int, str]
    attempt_id: int | None = None

class AssessmentViolationReport(BaseModel):
    attempt_id: int
    violation_type: str    # tab_switch | blur | fullscreen_exit
    violation_level: int   # 1 | 2 | 3
    details: str | None = None

class AssessmentSubmit(BaseModel):
    answers: dict[int, str]
    attempt_id: int | None = None
    auto_submitted: bool = False
    violation_count: int = 0
    time_taken_seconds: int | None = None

class AssessmentReview(BaseModel):
    verdict: str           # approved | rejected
    grant_extra_attempt: bool = False

class EvidenceReview(BaseModel):
    status: str

class CompletionCreate(BaseModel):
    application_id: int
    demonstrated_skill_ids: list[int]
    evidence_ids: list[int] = Field(default_factory=list)

class AIDraftRequest(BaseModel):
    skill_id: int
    trade: str
    count: int = Field(default=5, ge=1, le=10)

class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    email: EmailStr
    role: str
    is_active: bool

class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    message: str
    is_read: bool
    created_at: datetime

# ─── Second Round schemas ─────────────────────────────────────────────────────

class GrantSecondRoundRequest(BaseModel):
    candidate_id: int
    extra_attempts: int = 1          # how many extra attempts to grant
    regenerate_exam: bool = False    # True = generate fresh questions
    deadline: Optional[str] = None  # ISO date string, optional
    notes: Optional[str] = None

class SetEligibilityVerdictRequest(BaseModel):
    candidate_id: int
    verdict: str  # eligible | not_eligible | pending

# ─── Viva schemas ────────────────────────────────────────────────────────────

class VivaShortlistCreate(BaseModel):
    candidate_id: int
    listing_id: int
    notes: Optional[str] = None

class VivaScheduleCreate(BaseModel):
    shortlist_id: int
    scheduled_at: Optional[str] = None  # ISO datetime string
    duration_minutes: Optional[int] = None
    interview_instructions: Optional[str] = None
    employer_message: Optional[str] = None

class VivaMonitoringEventCreate(BaseModel):
    session_id: int
    event_type: str
    severity: int = 1
    details: Optional[str] = None

class VivaReportCreate(BaseModel):
    session_id: int
    technical_rating: Optional[int] = None
    communication_rating: Optional[int] = None
    problem_solving_rating: Optional[int] = None
    employer_feedback: Optional[str] = None
    final_decision: Optional[str] = None  # selected | rejected | hold

class VivaReportUpdate(BaseModel):
    technical_rating: Optional[int] = None
    communication_rating: Optional[int] = None
    problem_solving_rating: Optional[int] = None
    employer_feedback: Optional[str] = None
    final_decision: Optional[str] = None

class VivaRespondRequest(BaseModel):
    response: str  # accepted | declined

class VivaStatusUpdate(BaseModel):
    status: str
    scheduled_at: Optional[str] = None
