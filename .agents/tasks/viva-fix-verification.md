# Live Viva WebRTC Fix — Manual Verification Checklist

## Setup

Start the backend and frontend:

```
# Terminal 1 — backend
cd "c:\Users\DELL\Documents\ApprenticeBridge-Backend-PRD 2"
.\venv311\Scripts\uvicorn.exe app.main:app --reload --port 8000

# Terminal 2 — frontend
cd "c:\Users\DELL\Documents\ApprenticeBridge-Next 3\ApprenticeBridge-Next 3"
npm run dev
```

Open two browser sessions:
- **Session A** — normal browser window, log in as the **employer** account.
- **Session B** — incognito / private window, log in as the **candidate** account.

Both must have a scheduled `VivaSession` in the database linking this employer to this candidate. Create one through the employer's shortlist → schedule flow if needed.

---

## 1. Joining the same room

**Session A (employer):** Navigate to Live Viva / Interviews → select the scheduled session → click **Start Interview**.

**Session B (candidate):** Navigate to My Interviews → find the same session → click **Join Early** or **Join Interview** → accept the consent dialog.

**Expected:**
- Browser console in both sessions shows `[Viva] WS URL: ws://localhost:8000/viva/ws/<id>?token=...`
- Both show the same session ID in the URL and in the room header (`Room #<id>`).
- Backend log prints `[Viva] employer connected to room <id>` and `[Viva] candidate connected to room <id>`.
- Both WebSocket connections reach `readyState === OPEN` (console: `[Viva] WebSocket opened`).

---

## 2. WebRTC negotiation

**Expected console output — Session A (employer):**
```
[Viva] peer_joined received — employer initiating offer
[Viva] Creating offer (initiator=employer)
[Viva] Sending ICE candidate   (repeats several times)
[Viva] ICE connection state: checking
[Viva] Received answer — setting remote description
[Viva] ICE connection state: connected
[Viva] Peer connection state: connected
```

**Expected console output — Session B (candidate):**
```
[Viva] peer_joined received
[Viva] Received offer — setting remote description and creating answer
[Viva] ICE candidate added immediately  (or "Buffering remote ICE candidate")
[Viva] ICE connection state: connected
[Viva] Peer connection state: connected
```

**Expected UI:** The "Waiting for employer…" / "Waiting for candidate…" overlays disappear. Status badge changes to **Video Connected**.

---

## 3. Video exchange

- **Session A** must show the candidate's camera in the main video panel.
- **Session B** must show the employer's camera in the main video panel.
- Each participant's own camera appears in the small **You** tile (bottom right).
- Neither video panel should be black or stuck on a placeholder.

---

## 4. Audio exchange

- Speak in Session A. Confirm the audio is audible in Session B.
- Speak in Session B. Confirm the audio is audible in Session A.
- Click the microphone button to mute in Session A. Confirm Session B no longer hears audio. Unmute; audio resumes.
- Clicking mute must not close or reset the peer connection (the remote video must keep playing).

---

## 5. Screen sharing

**In Session B (candidate):**
- Click the **screen-share** button (monitor icon in the control bar).
- Grant screen-share permission when the browser prompts.

**Expected:**
- Session B console: `[Viva] Screen track added to PeerConnection — triggering renegotiation offer` and `[Viva] Renegotiation offer sent after adding screen track`.
- Session A console: `[Viva] Received offer` (renegotiation) and `[Viva] Remote screen-share stream attached to screenShareRef (employer)`.
- **Session A** shows the candidate's screen in the **Screen** panel (bottom-right tile).
- **Session B** shows its own screen in the **Screen** panel.
- Status toast in Session A: "Candidate started screen sharing".

**Stop sharing (close the browser share dialog or click Stop):**
- Both sessions show a toast / message that screen sharing stopped.
- Session A's screen panel shows `(stopped)` label.

---

## 6. Timer synchronisation

- Note the elapsed time shown in Session A after it has been running for at least 30 seconds.
- Open Session B at that point (candidate joins late).
- Session B's timer must show approximately the same elapsed time (within ±2 s), not start from `00:00`.

**Reconnect test:** Refresh Session B. After the page reloads and rejoins, the timer must resume from the correct server-authoritative elapsed time, not reset to zero.

---

## 7. Camera on/off controls

- Click the camera button in Session A. Session A's local **You** tile goes black and the remote video in Session B shows a black frame.
- Click camera on again. Both sides restore video.
- Same test for Session B.
- Neither action should cause a WebSocket disconnect, a WebRTC renegotiation error, or a blank status overlay.

---

## 8. Leaving and reconnecting

**Session B:** Click **End Interview** (red button).
- Session A shows toast "Peer disconnected" and status overlay reappears with "Waiting for candidate...".
- Backend log: `[Viva] candidate disconnected from room <id>`.

**Session B** navigates back to My Interviews and re-clicks **Join Interview**.
- Session A's status changes back to **Video Connected** once the new WebRTC connection establishes.
- Video appears again on both sides.
- Timer on Session B resumes from the server elapsed time, not from zero.

---

## 9. Duplicate peer_joined guard (simultaneous join)

Open both sessions and click their respective join buttons within 1–2 seconds of each other.

**Check Session A console:** `[Viva] peer_joined received` should appear only **once** followed by `[Viva] Creating offer`. If a second `peer_joined` arrives, the console should log `[Viva] peer_joined received but offer already sent — skipping duplicate`. There must NOT be two separate `[Viva] Creating offer` entries.

---

## 10. Accept / Decline invitation (candidate)

Create a new scheduled interview (employer side) but do not join it yet.

**Session B (candidate):** Navigate to My Interviews. The session card for a session where `candidate_response` is `null` and status is `scheduled` must show **Accept** and **Decline** buttons below the status badge.

- Click **Accept**. The session list refreshes, and the Accept/Decline buttons disappear (because `candidate_response` is now `'accepted'`).
- Create another scheduled session and click **Decline**. Same behavior — buttons disappear after response.

---

## 11. Debug panel visibility

- In development mode (`npm run dev`), the **Connection Debug** panel is visible in the interview room UI.
- In production mode (after `npm run build && npm start`), the **Connection Debug** panel is **not rendered**.

---

## Pass criteria

| # | Check | Pass condition |
|---|-------|---------------|
| 1 | Same room | Both sessions share the same room ID; backend confirms two participants |
| 2 | WebRTC negotiation | Both consoles reach `Peer connection state: connected` |
| 3 | Video exchange | Each side sees the other's camera feed live |
| 4 | Audio exchange | Speech is audible across sessions; mute/unmute works |
| 5 | Screen sharing | Employer sees candidate's shared screen; stop event propagates |
| 6 | Timer sync | Late-joining candidate's timer matches employer's; reconnect preserves elapsed time |
| 7 | Camera controls | Camera on/off does not break peer connection |
| 8 | Reconnect | Reconnecting restores video and correct timer |
| 9 | Duplicate offer guard | At most one offer is created per connection phase |
| 10 | Accept/Decline | Buttons appear for uninvited sessions; calling the endpoint removes them |
| 11 | Debug panel | Hidden in production build |
