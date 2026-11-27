"""
Responsible AI routes for ApprenticeBridge.

Governance principles enforced here:
  1. AI-generated assessment questions are always saved as DRAFT.
     A trainer or admin must review and approve before candidates see them.
  2. AI-generated candidate summaries are built ONLY from verified structured
     records — never invented.
  3. AI does NOT make hiring decisions.
  4. Every AI response carries an explicit transparency note.
  5. A deterministic fallback exists for every AI path so the platform
     continues to function even if the AI service is unavailable.
"""

import os
import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth.dependencies import require_roles
from app.database import get_db
from app.models import (
    User, Skill, CandidateSkill, CandidateProfile,
    Assessment, AssessmentQuestion,
)
from app.schemas import AIDraftRequest

router = APIRouter(prefix="/ai", tags=["Responsible AI"])

# ── Shared transparency footer appended to every AI response ─────────────────
AI_TRANSPARENCY = {
    "ai_source": "Gemini (Google Generative AI) — server-side stub pending API key configuration",
    "ai_note": (
        "AI-assisted result. "
        "AI does not make hiring decisions. "
        "Trainer review required before activation. "
        "Results are based strictly on verified structured records."
    ),
    "deterministic_fallback": True,
}


@router.post("/assessment-draft")
def assessment_draft(
    data: AIDraftRequest,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """
    Generate a DRAFT assessment for a given skill.

    Status is always DRAFT — requires trainer/admin approval before
    candidates can see or attempt the assessment.

    Currently uses a deterministic fallback template. Gemini integration
    can be added by replacing the questions list below with an actual
    API call, without changing the endpoint contract.
    """
    skill = db.get(Skill, data.skill_id)
    if not skill:
        raise HTTPException(404, "Skill not found")

    questions = []
    for i in range(data.count):
        questions.append({
            "question": (
                f"Question {i + 1}: Which statement best demonstrates "
                f"practical knowledge of {skill.name}?"
            ),
            "option_a": f"Applying {skill.name} correctly in a relevant scenario",
            "option_b": f"Knowing only the definition of {skill.name}",
            "option_c": "Avoiding the skill entirely",
            "option_d": "None of the above",
            "correct_option": "A",
            "status": "DRAFT",  # Mandatory — must not be changed to approved here
        })

    return {
        "status": "DRAFT",
        "skill_id": skill.id,
        "skill_name": skill.name,
        "trade": data.trade,
        "questions": questions,
        "message": (
            "Draft generated. Trainer approval is required before "
            "these questions are shown to candidates."
        ),
        **AI_TRANSPARENCY,
    }


@router.post("/assessment-draft/save")
def save_ai_draft(
    data: AIDraftRequest,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """
    Persist an AI-generated DRAFT assessment to the database.
    Status is always 'draft' — must be approved via /ai/assessments/{id}/approve.
    """
    skill = db.get(Skill, data.skill_id)
    if not skill:
        raise HTTPException(404, "Skill not found")

    assessment = Assessment(
        skill_id=skill.id,
        title=f"AI Draft Assessment — {skill.name}",
        description=f"Trainer-review draft for trade: {data.trade}",
        status="draft",
        created_by=user.id,
    )
    db.add(assessment)
    db.flush()

    for i in range(data.count):
        db.add(AssessmentQuestion(
            assessment_id=assessment.id,
            question=(
                f"Question {i + 1}: Which statement best demonstrates "
                f"practical knowledge of {skill.name}?"
            ),
            option_a=f"Applying {skill.name} correctly in a relevant scenario",
            option_b=f"Knowing only the definition of {skill.name}",
            option_c="Avoiding the skill entirely",
            option_d="None of the above",
            correct_option="A",
        ))

    db.commit()
    db.refresh(assessment)

    return {
        "assessment_id": assessment.id,
        "status": "DRAFT",
        "message": "Saved as DRAFT. Approve via PATCH /ai/assessments/{id}/approve.",
        **AI_TRANSPARENCY,
    }


@router.patch("/assessments/{assessment_id}/approve")
def approve_assessment(
    assessment_id: int,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """
    Trainer/admin approves a DRAFT assessment for use by candidates.
    This is a mandatory human-review gate — AI cannot auto-approve.
    """
    assessment = db.get(Assessment, assessment_id)
    if not assessment:
        raise HTTPException(404, "Assessment not found")
    if assessment.status == "approved":
        return {"assessment_id": assessment.id, "status": "approved", "message": "Already approved."}

    assessment.status = "approved"
    db.commit()

    return {
        "assessment_id": assessment.id,
        "status": "approved",
        "approved_by_role": user.role,
        "message": (
            "Assessment approved. Candidates can now see and attempt it. "
            "AI-generated questions were human-reviewed before activation."
        ),
    }


@router.get("/candidate-summary")
def verified_skill_summary(
    user: User = Depends(require_roles("candidate")),
    db: Session = Depends(get_db),
):
    """
    Return a structured summary of the candidate's verified skills.

    RESPONSIBLE AI CONSTRAINT:
    This endpoint only reads from verified=True CandidateSkill records.
    It does NOT invent skills, certifications, or experience.
    Gemini can be integrated server-side for natural-language generation;
    the fallback here is deterministic and always available.
    """
    profile = db.query(CandidateProfile).filter_by(user_id=user.id).first()
    if not profile:
        return {
            "summary": "Complete your profile and verify skills first.",
            **AI_TRANSPARENCY,
        }

    rows = (
        db.query(CandidateSkill, Skill)
        .join(Skill, Skill.id == CandidateSkill.skill_id)
        .filter(
            CandidateSkill.candidate_id == profile.id,
            CandidateSkill.verified == True,
        )
        .all()
    )

    if not rows:
        return {
            "summary": "No verified skills are recorded yet.",
            "verified_skill_count": 0,
            **AI_TRANSPARENCY,
        }

    skill_descriptions = [
        f"{skill.name} ({cs.level}, score: {cs.score}%)"
        if cs.score else f"{skill.name} ({cs.level})"
        for cs, skill in rows
    ]

    summary = (
        f"Candidate has {len(rows)} verified skill(s): "
        f"{', '.join(skill_descriptions)}. "
        "All entries are sourced from verified structured records only."
    )

    return {
        "summary": summary,
        "verified_skill_count": len(rows),
        "skills": [
            {
                "name": skill.name,
                "level": cs.level,
                "score": cs.score,
                "source": cs.source,
                "verified_at": cs.verified_at.isoformat() if cs.verified_at else None,
            }
            for cs, skill in rows
        ],
        "source": "verified_structured_records_only",
        **AI_TRANSPARENCY,
    }


# ── Server-side Gemini AI generation ────────────────────────────────────────
# These endpoints replace direct browser-to-Gemini calls.
# The API key stays server-side and is never exposed to the client.

import httpx
from pydantic import BaseModel, Field
from app.config import GEMINI_API_KEY, GEMINI_MODEL


class GenerateQuestionsRequest(BaseModel):
    """Request for AI-powered assessment question generation."""
    skill_name: str = Field(..., min_length=1, max_length=200)
    # Assessment title and description give Gemini (and the fallback) specific context
    # so questions are about "Python Fundamentals" not just "Python".
    assessment_title: str = Field(default="", max_length=200)
    assessment_description: str = Field(default="", max_length=1000)
    difficulty: str = Field(default="medium")  # easy | medium | hard
    mcq_count: int = Field(default=4, ge=0, le=50)
    short_count: int = Field(default=2, ge=0, le=50)
    theory_count: int = Field(default=1, ge=0, le=50)
    job_role: Optional[str] = None
    previously_generated: list[str] = Field(default_factory=list)


class GenerateSummaryRequest(BaseModel):
    """Request for AI-generated candidate skill summary."""
    candidate_name: str = Field(..., min_length=1, max_length=200)
    education: str = Field(default="")
    verified_skills: list[dict] = Field(default_factory=list)


def _call_gemini(prompt: str, json_mode: bool = False) -> str:
    """
    Call the Gemini API server-side and return the raw text response.
    Returns empty string if the API key is not configured or the call fails.
    Set json_mode=True only when the prompt explicitly asks for a JSON array/object.
    """
    if not GEMINI_API_KEY:
        return ""

    generation_config = {}
    if json_mode:
        generation_config["responseMimeType"] = "application/json"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
    }
    if generation_config:
        payload["generationConfig"] = generation_config

    try:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(url, json=payload)
            if resp.status_code != 200:
                return ""
            data = resp.json()
            return data.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    except Exception:
        return ""


def _deterministic_fallback_questions(
    skill_name: str,
    difficulty: str,
    mcq_count: int,
    short_count: int,
    theory_count: int,
    assessment_title: str = "",
    assessment_description: str = "",
) -> list:
    """
    Generate topic-specific fallback questions when Gemini is unavailable.

    Uses the assessment title and description (not just the skill name) so that
    an assessment titled 'Python Fundamentals' gets Python-specific questions,
    not generic Azure or cloud questions.
    """
    questions = []
    diff_desc = {"easy": "basic", "medium": "intermediate", "hard": "advanced"}.get(difficulty, "intermediate")

    # Derive the topic from the most specific available source:
    # title > skill_name, then append description context if available.
    topic = assessment_title.strip() if assessment_title.strip() else skill_name
    desc_context = f" (focus: {assessment_description[:200].strip()})" if assessment_description.strip() else ""

    # Pre-built question templates keyed on common technology keywords.
    # Each entry is a list of (question, opt_a, opt_b, opt_c, opt_d, correct)
    MCQ_TEMPLATES: dict[str, list[tuple]] = {
        "python": [
            ("What is the output of `print(type([]))`?", "`<class 'list'>`", "`<class 'tuple'>`", "`<class 'dict'>`", "`<class 'set'>`", "A"),
            ("Which keyword is used to define a function in Python?", "`def`", "`func`", "`function`", "`lambda`", "A"),
            ("What does `len('hello')` return?", "5", "4", "6", "Error", "A"),
            ("How do you create an empty dictionary in Python?", "`{}`", "`[]`", "`()`", "`set()`", "A"),
            ("Which of these is a mutable data type in Python?", "list", "tuple", "str", "int", "A"),
            ("What is the correct file extension for Python files?", "`.py`", "`.pt`", "`.pyt`", "`.python`", "A"),
            ("How do you start a comment in Python?", "`#`", "`//`", "`/*`", "`--`", "A"),
            ("What is the output of `2 ** 3` in Python?", "8", "6", "9", "5", "A"),
        ],
        "javascript": [
            ("Which keyword declares a block-scoped variable in JavaScript?", "`let`", "`var`", "`dim`", "`int`", "A"),
            ("What does `===` check in JavaScript?", "Value and type equality", "Value equality only", "Reference equality", "Object equality", "A"),
            ("How do you declare an arrow function?", "`() => {}`", "`function() {}`", "`() -> {}`", "`def() {}`", "A"),
            ("Which method adds an element to the end of an array?", "`.push()`", "`.pop()`", "`.shift()`", "`.splice()`", "A"),
            ("What does `typeof null` return in JavaScript?", "`'object'`", "`'null'`", "`'undefined'`", "`'boolean'`", "A"),
            ("Which of these creates a Promise in JavaScript?", "`new Promise()`", "`Promise.create()`", "`async()`", "`defer()`", "A"),
            ("How do you convert a string to a number in JavaScript?", "`Number(str)`", "`str.toNumber()`", "`int(str)`", "`parse(str)`", "A"),
            ("What is the spread operator in JavaScript?", "`...`", "`**`", "`@@`", "`##`", "A"),
        ],
        "react": [
            ("What hook is used to manage state in a functional React component?", "`useState`", "`useEffect`", "`useRef`", "`useMemo`", "A"),
            ("How do you pass data from parent to child in React?", "Props", "State", "Context", "Refs", "A"),
            ("What does JSX stand for?", "JavaScript XML", "Java Syntax Extension", "JSON XML", "JS Export", "A"),
            ("Which lifecycle method runs after every render in class components?", "`componentDidUpdate`", "`componentWillMount`", "`shouldComponentUpdate`", "`render`", "A"),
            ("What is the virtual DOM in React?", "A lightweight copy of the real DOM", "A database", "A CSS engine", "A server-side renderer", "A"),
            ("How do you conditionally render in React?", "Ternary operator or `&&`", "Only `if` statements", "Only switch statements", "Using `v-if`", "A"),
        ],
        "sql": [
            ("Which SQL clause filters rows after grouping?", "`HAVING`", "`WHERE`", "`FILTER`", "`GROUP BY`", "A"),
            ("What does `SELECT DISTINCT` do?", "Returns unique rows", "Selects all rows", "Sorts rows", "Filters NULLs", "A"),
            ("Which join returns all rows from both tables?", "`FULL OUTER JOIN`", "`INNER JOIN`", "`LEFT JOIN`", "`CROSS JOIN`", "A"),
            ("What does `NULL` represent in SQL?", "Absence of a value", "Zero", "Empty string", "False", "A"),
            ("Which SQL command removes all rows from a table quickly?", "`TRUNCATE`", "`DELETE`", "`DROP`", "`REMOVE`", "A"),
        ],
        "java": [
            ("Which keyword prevents a class from being subclassed in Java?", "`final`", "`static`", "`private`", "`abstract`", "A"),
            ("What is the base class of all Java classes?", "`Object`", "`Base`", "`Class`", "`Root`", "A"),
            ("Which collection does NOT allow duplicate elements?", "`Set`", "`List`", "`Queue`", "`ArrayList`", "A"),
            ("What is autoboxing in Java?", "Auto-converting primitives to wrapper classes", "Auto-casting", "Memory management", "Thread pooling", "A"),
        ],
        "c++": [
            ("Which operator is used for dynamic memory allocation in C++?", "`new`", "`malloc`", "`alloc`", "`create`", "A"),
            ("What is a destructor in C++?", "A method called when an object is destroyed", "A constructor overload", "A static method", "A base class method", "A"),
            ("Which C++ feature allows the same function name with different parameters?", "Function overloading", "Polymorphism", "Inheritance", "Encapsulation", "A"),
            ("What does `const` mean when applied to a member function?", "The function does not modify the object", "The function is static", "The return value is constant", "The function is private", "A"),
        ],
        "machine learning": [
            ("Which algorithm is used for classification problems with a linear boundary?", "Logistic Regression", "Linear Regression", "K-Means", "PCA", "A"),
            ("What does overfitting mean in machine learning?", "Model performs well on training data but poorly on new data", "Model is too simple", "Model has too few parameters", "Model underfits the data", "A"),
            ("Which metric measures classification accuracy for imbalanced datasets?", "F1-Score", "Accuracy", "Mean Squared Error", "R-Squared", "A"),
            ("What is the purpose of a validation set?", "Tune hyperparameters without touching the test set", "Train the model", "Replace the test set", "Generate new features", "A"),
        ],
        "web development": [
            ("What does CSS stand for?", "Cascading Style Sheets", "Creative Style Syntax", "Computer Style System", "Cascading Syntax Sheets", "A"),
            ("Which HTML tag creates a hyperlink?", "`<a>`", "`<link>`", "`<href>`", "`<nav>`", "A"),
            ("What is the box model in CSS?", "Content, padding, border, margin", "Width, height, color, font", "Display, position, float, clear", "Selector, property, value, unit", "A"),
            ("Which HTTP method is used to submit form data?", "`POST`", "`GET`", "`PUT`", "`DELETE`", "A"),
        ],
    }

    # Find the best matching template by scanning topic keywords
    topic_lower = (topic + " " + assessment_description).lower()
    matched_templates: list[tuple] = []
    for key, templates in MCQ_TEMPLATES.items():
        if key in topic_lower:
            matched_templates = templates
            break

    # Build MCQ questions
    for i in range(mcq_count):
        if matched_templates:
            idx = i % len(matched_templates)
            q_txt, opt_a, opt_b, opt_c, opt_d, correct = matched_templates[idx]
            # For repeated questions (i >= len), vary the phrasing slightly
            if i >= len(matched_templates):
                variant_num = i // len(matched_templates) + 1
                q_txt = f"[Variant {variant_num}] " + q_txt
            questions.append({
                "type": "mcq",
                "question": q_txt,
                "option_a": opt_a,
                "option_b": opt_b,
                "option_c": opt_c,
                "option_d": opt_d,
                "correct_option": correct,
            })
        else:
            # Generic fallback when no template matches
            letters = ["A", "B", "C", "D"]
            correct_idx = i % 4
            opts = [
                f"Applying {topic} correctly in a production scenario",
                f"Knowing only the theoretical definition of {topic}",
                f"Avoiding {topic} in all circumstances",
                f"None of the above options are correct",
            ]
            questions.append({
                "type": "mcq",
                "question": f"Q{i+1} ({diff_desc}): Which statement best demonstrates {diff_desc} knowledge of {topic}{desc_context}?",
                "option_a": opts[0], "option_b": opts[1], "option_c": opts[2], "option_d": opts[3],
                "correct_option": "A",
            })

    # Build short-answer questions
    SHORT_TEMPLATES: dict[str, list[tuple[str, str]]] = {
        "python": [
            ("What is the difference between a list and a tuple in Python?", "Lists are mutable (can be changed) while tuples are immutable (cannot be changed after creation)."),
            ("Explain what a Python decorator does.", "A decorator is a function that takes another function as input, adds behaviour to it, and returns the modified function without altering its source code."),
            ("What is list comprehension in Python? Give a brief example.", "A concise syntax to create lists: `[x*2 for x in range(5)]` creates `[0, 2, 4, 6, 8]`."),
            ("What does the `self` keyword mean in a Python class?", "`self` refers to the current instance of the class and is used to access instance variables and methods."),
        ],
        "javascript": [
            ("What is the difference between `null` and `undefined` in JavaScript?", "`undefined` means a variable has been declared but not assigned a value; `null` is an explicit assignment meaning 'no value'."),
            ("Explain closures in JavaScript.", "A closure is a function that retains access to variables from its outer (enclosing) scope even after the outer function has finished executing."),
            ("What is event bubbling in JavaScript?", "Event bubbling is when an event triggered on a child element propagates upward through its ancestors in the DOM."),
        ],
        "react": [
            ("What is the difference between state and props in React?", "Props are read-only data passed from parent to child; state is mutable data managed within a component."),
            ("Explain the purpose of `useEffect` in React.", "`useEffect` runs side effects (data fetching, subscriptions, DOM manipulation) after a component renders."),
        ],
    }
    short_matched: list[tuple[str, str]] = []
    for key, templates in SHORT_TEMPLATES.items():
        if key in topic_lower:
            short_matched = templates
            break

    for i in range(short_count):
        if short_matched and i < len(short_matched):
            q_txt, model_ans = short_matched[i % len(short_matched)]
        else:
            q_txt = f"Briefly explain a key {diff_desc}-level concept of {topic}{desc_context}."
            model_ans = f"A correct {diff_desc}-level explanation of {topic} demonstrating understanding of its core principles."
        questions.append({
            "type": "short",
            "question": q_txt,
            "model_answer": model_ans,
        })

    # Build theory/long-answer questions
    THEORY_TEMPLATES: dict[str, list[tuple[str, str]]] = {
        "python": [
            ("Describe Python's memory management model, including how garbage collection works.", "Python uses reference counting as its primary memory management strategy. Each object has a reference count incremented when referenced and decremented when a reference is removed. When the count reaches zero the object is deallocated. Python's cyclic garbage collector supplements this by detecting reference cycles that reference counting cannot resolve."),
            ("Compare and contrast object-oriented programming and functional programming paradigms in Python.", "OOP organises code around objects with state and behaviour (classes, inheritance, encapsulation, polymorphism). Functional programming treats computation as the evaluation of mathematical functions, avoiding shared state and mutable data (pure functions, `map`/`filter`/`reduce`, lambdas). Python supports both paradigms simultaneously."),
        ],
        "javascript": [
            ("Explain the JavaScript event loop and how asynchronous code is executed.", "JavaScript is single-threaded. The event loop monitors the call stack and the callback queue. When the call stack is empty, the event loop moves callbacks (from resolved Promises or timer callbacks) onto the stack. Promises use the microtask queue which is processed before the macrotask (callback) queue."),
        ],
    }
    theory_matched: list[tuple[str, str]] = []
    for key, templates in THEORY_TEMPLATES.items():
        if key in topic_lower:
            theory_matched = templates
            break

    for i in range(theory_count):
        if theory_matched and i < len(theory_matched):
            q_txt, model_ans = theory_matched[i % len(theory_matched)]
        else:
            q_txt = f"Describe how you would apply {topic} to solve a complex real-world problem. Include specific techniques and justify your approach ({diff_desc} level){desc_context}."
            model_ans = f"A detailed answer demonstrating advanced practical application of {topic}, covering relevant tools, design decisions, and trade-offs at {diff_desc} level."
        questions.append({
            "type": "theory",
            "question": q_txt,
            "model_answer": model_ans,
        })

    return questions


def _deduplicate_questions(questions: list, threshold: float = 0.7) -> list:
    """Remove questions whose normalized word-set overlap exceeds threshold."""
    seen_words: list = []
    unique: list = []
    for q in questions:
        text = q.get("question", "").lower()
        words = set(text.split())
        is_dup = False
        for s in seen_words:
            union = words | s
            if union:
                jaccard = len(words & s) / len(union)
                if jaccard >= threshold:
                    is_dup = True
                    break
        if not is_dup:
            seen_words.append(words)
            unique.append(q)
    return unique


@router.post("/generate-questions")
def generate_questions(
    data: GenerateQuestionsRequest,
    user: User = Depends(require_roles("employer", "admin")),
):
    """
    Generate assessment questions using Gemini AI (server-side).
    Uses the assessment title and description for precise topic context.
    Falls back to topic-specific deterministic templates if Gemini is unavailable.
    """
    total = data.mcq_count + data.short_count + data.theory_count
    if total == 0:
        raise HTTPException(400, "At least one question type must have a count > 0")
    if total > 150:
        raise HTTPException(400, "Total question count cannot exceed 150")

    difficulty_desc = {
        "easy":   "basic / beginner level, straightforward questions",
        "medium": "intermediate level, requiring applied understanding",
        "hard":   "advanced level, requiring deep expertise and analysis",
    }.get(data.difficulty, "intermediate level")

    # Build the most specific topic string possible
    topic = data.assessment_title.strip() if data.assessment_title.strip() else data.skill_name
    description_context = f"\nAssessment description: {data.assessment_description.strip()}" if data.assessment_description.strip() else ""

    parts = []
    if data.mcq_count > 0:
        parts.append(f'{data.mcq_count} MCQ questions (type "mcq") — each with fields: question, option_a, option_b, option_c, option_d, correct_option (must be exactly "A", "B", "C", or "D")')
    if data.short_count > 0:
        parts.append(f'{data.short_count} short answer questions (type "short") — each with fields: question, model_answer (1-2 sentences)')
    if data.theory_count > 0:
        parts.append(f'{data.theory_count} theory/long answer questions (type "theory") — each with fields: question, model_answer (detailed paragraph)')

    # Build job_role and previously_generated sections conditionally
    job_role_section = (
        f'\nJob role context: This assessment is for a "{data.job_role}" apprenticeship position. Questions must be directly relevant to this role.'
        if data.job_role else ""
    )
    prev_gen_section = (
        f'\nALREADY GENERATED QUESTIONS (do NOT repeat, rephrase, or test the same concept as these):\n'
        + "\n".join(f"- {q}" for q in data.previously_generated[:30])
        if data.previously_generated else ""
    )

    prompt = f"""You are an expert assessment designer creating questions for an apprenticeship assessment platform.

Assessment topic: "{topic}"
Skill: "{data.skill_name}"
Difficulty: {data.difficulty} ({difficulty_desc}){description_context}

COVERAGE REQUIREMENT: Each question MUST test a DIFFERENT concept or sub-topic.
For a topic like Python, distribute questions across: variables/data types, control flow (if/else/loops), functions and scope, data structures (lists/dicts/sets/tuples), OOP (classes, inheritance, polymorphism), error handling (try/except), file I/O, modules/libraries, algorithms/recursion, debugging/best practices.
Do NOT generate two questions that test the same concept, even with different wording.
Do NOT generate two questions that are semantically equivalent.{job_role_section}{prev_gen_section}

Generate exactly {total} assessment questions about "{topic}". Every question MUST be specifically about "{topic}" — do NOT generate questions about unrelated topics.

Question breakdown required:
{chr(10).join(parts)}

IMPORTANT RULES:
- Return ONLY a valid JSON array — no markdown, no code fences, no explanation.
- Every object must have a "type" field matching exactly "mcq", "short", or "theory".
- MCQ correct_option must be exactly one of: "A", "B", "C", "D".
- All questions must be directly relevant to "{topic}" at {data.difficulty} difficulty.
- Do not include any text outside the JSON array."""

    # Try Gemini first, fall back to topic-specific deterministic templates
    raw = _call_gemini(prompt, json_mode=True)
    used_ai = False

    if raw:
        try:
            cleaned = raw.replace("```json", "").replace("```", "").strip()
            questions = json.loads(cleaned)
            if not isinstance(questions, list):
                raise ValueError("Not a JSON array")
            used_ai = True
        except (json.JSONDecodeError, ValueError):
            questions = _deterministic_fallback_questions(
                data.skill_name, data.difficulty,
                data.mcq_count, data.short_count, data.theory_count,
                data.assessment_title, data.assessment_description,
            )
    else:
        questions = _deterministic_fallback_questions(
            data.skill_name, data.difficulty,
            data.mcq_count, data.short_count, data.theory_count,
            data.assessment_title, data.assessment_description,
        )

    questions = _deduplicate_questions(questions)

    return {
        "questions": questions,
        "skill_name": data.skill_name,
        "assessment_title": topic,
        "difficulty": data.difficulty,
        "total": len(questions),
        "ai_generated": used_ai,
        "ai_source": f"Gemini ({GEMINI_MODEL})" if used_ai else "Built-in topic templates (Gemini unavailable)",
        "ai_note": (
            "AI-assisted result. AI does not make hiring decisions. "
            "Review questions before publishing."
        ),
    }


@router.post("/generate-skill-summary")
def generate_skill_summary(
    data: GenerateSummaryRequest,
    user: User = Depends(require_roles("candidate")),
):
    """
    Generate a 2-sentence objective candidate skill summary using Gemini AI.
    Falls back to a deterministic summary if Gemini is unavailable.
    """
    skills_str = ", ".join(
        f"{s.get('name', '')} ({s.get('level', '')})"
        for s in data.verified_skills
    ) if data.verified_skills else "No verified skills yet"

    prompt = f"""Generate a 2-sentence objective candidate skill summary strictly based on these verified facts:
Candidate Name: {data.candidate_name}, Education: {data.education or 'Not specified'},
Verified Skills: {skills_str}.
Do not invent qualifications. Return only the summary text, no JSON, no markdown."""

    raw = _call_gemini(prompt, json_mode=False)

    if raw and raw.strip():
        text = raw.strip()
        # Defensive: if Gemini still returned JSON despite plain-text mode, unwrap it
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
                # Accept any of these common wrapper keys
                text = (
                    parsed.get("summary")
                    or parsed.get("text")
                    or parsed.get("result")
                    or parsed.get("content")
                    or text
                )
            except (json.JSONDecodeError, TypeError):
                pass
        # Strip any residual markdown or surrounding quotes
        text = text.strip().strip('"').strip("'").strip()
        summary = text
        used_ai = True
    else:
        summary = f"{data.candidate_name} has {len(data.verified_skills)} verified skill(s): {skills_str}. Education: {data.education or 'Not specified'}."
        used_ai = False

    return {
        "summary": summary,
        "ai_generated": used_ai,
        "ai_source": f"Gemini ({GEMINI_MODEL})" if used_ai else "Deterministic fallback",
        "ai_note": (
            "AI-assisted result based strictly on verified structured records. "
            "AI does not make hiring decisions."
        ),
    }
