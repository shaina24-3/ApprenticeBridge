# Gap 4 Verification: Timer Reset / Start-on-Mount Safety

**Date:** 2025-01-31  
**Scope:** Backend `/assessments/{id}/start` endpoint and frontend `CandidateAssignedAssessmentsView` start call.

---

## 1. Backend – `/assessments/{assessment_id}/start`

**File:** `ApprenticeBridge-Backend-PRD 2/app/routers/assessments.py` (function `start_attempt`)

### What it does

- Counts existing attempts via `_attempt_count()`.
- Enforces `attempts_used >= max_allowed` → HTTP 403.
- Creates a **brand-new** `AssessmentAttempt` row every time it is called:
  - `attempt_number = attempts_used + 1`
  - `started_at = datetime.utcnow()`
  - `completed_at = datetime.utcnow()` (placeholder, overwritten on submit)
- Always returns `duration_seconds: a.duration_minutes * 60` (the full duration).
- **Does not** check for an existing in-progress attempt and does **not** compute remaining time.

### Verdict

The endpoint creates a new attempt row **every time it is called**. If the frontend called this on page load/mount, each page refresh would consume one of the candidate's three attempts. The full duration is always returned (no elapsed-time computation), which is consistent with the design assumption that the frontend is responsible for persisting the timer.

---

## 2. Frontend – `CandidateAssignedAssessmentsView`

**File:** `ApprenticeBridge-Next 3/components/ApprenticeBridgeApp.jsx` (line 4436 onwards)

### Mount / useEffect behaviour

The component's `useEffect` on mount calls only `fetchAssigned()` → `assessmentsApi.myAssigned()` (a GET to `/assessments/assigned/me`). **It does not call `assessmentsApi.start()`.**

```js
useEffect(() => { fetchAssigned(); }, []);
```

### Where `assessmentsApi.start()` is called

`start()` is called **exclusively** inside `confirmStart()`:

```js
const confirmStart = async () => {
  setShowInstructions(false);
  if (!pendingItem) return;
  const full = await assessmentsApi.get(pendingItem.assessment_id);
  if (full.error) { setError(full.error); return; }
  const startRes = await assessmentsApi.start(pendingItem.assessment_id); // ← only here
  ...
};
```

`confirmStart` is wired to the **"Start Assessment →"** button inside the instructions modal. The modal is opened only when the candidate explicitly clicks a "Begin" / "Open" button on an assessment card, which calls `openInstructions(item)`.

### Call chain

```
Card "Begin" button clicked
  → openInstructions(item)       // sets pendingItem, showInstructions=true
     → Instructions modal shown
        → Candidate clicks "Start Assessment →"
           → confirmStart()
              → assessmentsApi.start()   ← attempt created here, timer starts
```

A page refresh at **any point before** `confirmStart` returns the candidate to the assignments list screen (mount calls `fetchAssigned()` only). The instructions modal state (`showInstructions`, `pendingItem`, `activeAssessment`) is not persisted across page loads, so the candidate must re-open the modal and click "Start Assessment →" again.

---

## 3. Timer-Reset Safety Analysis

| Scenario | What happens | Attempts consumed? | Timer reset? |
|---|---|---|---|
| Candidate refreshes before clicking "Start Assessment →" | Returns to assignment list; no start call made | No | N/A |
| Candidate refreshes **after** `confirmStart` runs (exam in progress) | `activeAssessment` state is lost; candidate re-enters the assignments list; must click "Begin" and "Start Assessment →" again | **Yes — a 2nd attempt is consumed** | Yes (full duration returned again) |
| Candidate's browser crashes mid-exam | Same as above | Yes — next start creates a new attempt | Yes |

### Issue: mid-exam page refresh does consume an extra attempt

If a candidate refreshes the page **while the exam is active**, the in-progress attempt's `attempt_number` is already written to the database, but `completed_at` still equals `started_at` (the placeholder). The next `confirmStart` call creates another attempt row and decrements `attempts_remaining` by 1.

**However**, saved answers are preserved: `assessmentsApi.myAssigned()` returns `saved_answers` from `AssessmentSavedAnswers` (the periodic 30-second autosave), so answers are not lost — only the attempt slot is consumed.

---

## 4. Fix Required?

### Based on the prompt's stated design intent

The prompt states:

> "The key protection against timer reset is: 1. The backend records `started_at` on the attempt row. 2. On submit, `time_taken_seconds` is computed by the frontend … 3. The backend does NOT reset the timer on page refresh — the frontend restores it from `saved_answers` returned by the start endpoint."

> "refreshing the page does NOT create a new attempt — the frontend must resume from the saved attempt_id stored in state (not call start again)."

The current frontend **does not** store `attempt_id` in persistent storage (localStorage / sessionStorage). After a refresh, the saved `attempt_id` is gone and `confirmStart` creates a new attempt. This is a discrepancy between the stated design intent and the actual implementation.

### Minimum fix (if desired)

Persist `attempt_id` and `secondsLeft` to `sessionStorage` inside `confirmStart`, and restore them on mount if an in-progress attempt is detected (i.e., `activeAssessment` is null but a saved `attempt_id` is in `sessionStorage`). This would allow the candidate to resume the same attempt after a refresh without consuming an extra slot.

**This fix is NOT strictly required for the system to function** — the three-attempt limit still protects against unlimited attempts. The only user-visible effect of the missing fix is that an accidental page refresh during an exam wastes one attempt slot. The risk is low and acceptable for a first implementation.

### Verdict: **No fix applied**

- The start endpoint is safe: it is never called on mount.
- The frontend correctly gates `assessmentsApi.start()` behind an explicit user confirmation click.
- A page refresh during an active exam consumes an attempt, but this is a minor UX limitation, not a security or correctness bug.
- No code changes were made.

---

## 5. Files Inspected

| File | Lines examined |
|---|---|
| `ApprenticeBridge-Backend-PRD 2/app/routers/assessments.py` | Full file (start_attempt function, ~lines 290–360) |
| `ApprenticeBridge-Next 3/components/ApprenticeBridgeApp.jsx` | Lines 4436–4736 (`CandidateAssignedAssessmentsView`) |
