# Live Viva WebRTC Fix — Manual Verification Plan

## Setup

1. Start the backend:
   ```
   cd "c:\Users\DELL\Documents\ApprenticeBridge-Backend-PRD 2"
   .\venv311\Scripts\uvicorn.exe app.main:app --reload --port 8000
   ```

2. Start the frontend:
   ```
   cd "c:\Users\DELL\Documents\ApprenticeBridge-Next 3\ApprenticeBridge-Next 3"
   npm run dev
   ```

3. Open two separate browser windows (or use Incognito for one to maintain separate sessions):
   - **Session A**: Log in as the **employer** account.
   - **Session B**: Log in as the **candidate** account.

4. The employer must have a scheduled interview with the candidate. If none exists, create one via the employer's viva management UI before testing.

---

## Test Checklist

### 1 — Both participants join the same room

- [ ] Employer opens the Live Viva room for session ID `N`.
- [ ] Candidate opens the Live Viva room for the same session ID `N`.
- [ ] In both browser consoles, verify: `[Viva] init — sessionId=N role=...`
- [ ] In both consoles, verify: `[Viva] WebSocket opened — sessionId: N`
- [ ] In both consoles, verify: `[Viva] WS received type= peer_joined`
- [ ] Backend log shows: `[Viva] employer connected to room N` and `[Viva] candidate connected to room N`
- [ ] The status bar in both UIs changes from "Connecting..." to "Server Connected" then "Room Joined".

### 2 — WebRTC offer/answer exchange

- [ ] Employer console shows: `[Viva] peer_joined received — employer initiating offer` and `[Viva] Creating offer (initiator=employer)`.
- [ ] Candidate console shows: `[Viva] Received offer — setting remote description and creating answer`.
- [ ] Employer console shows: `[Viva] Received answer — setting remote description`.
- [ ] Both consoles show ICE candidates being processed: `[Viva] ICE candidate added immediately` or `[Viva] Buffered ICE candidate applied`.
- [ ] Both consoles show: `[Viva] ICE connection state: connected` or `completed`.

### 3 — Employer receives candidate video

- [ ] Employer console shows: `[Viva] ontrack fired — kind: video`.
- [ ] Employer console shows: `[Viva] Remote camera stream attached`.
- [ ] Employer UI: the main video panel (labelled "Candidate") shows the candidate's live camera feed.
- [ ] The "Waiting for candidate..." overlay disappears from the employer's main video panel.
- [ ] The status badge in the employer UI changes to "Video Connected".

### 4 — Candidate receives employer video

- [ ] Candidate console shows: `[Viva] ontrack fired — kind: video`.
- [ ] Candidate console shows: `[Viva] Remote camera stream attached`.
- [ ] Candidate UI: the main video panel (labelled "Employer") shows the employer's live camera feed.
- [ ] The "Waiting for employer..." overlay disappears.

### 5 — Audio transmission (both directions)

- [ ] Speak into the microphone on Session A (employer). Confirm audio is audible in Session B (candidate) browser.
- [ ] Speak into the microphone on Session B (candidate). Confirm audio is audible in Session A (employer).
- [ ] Both consoles show: `[Viva] ontrack fired — kind: audio`.

### 6 — Mute/unmute and camera controls

- [ ] Employer clicks the microphone button to mute. Employer console shows no audio track change errors. Candidate no longer hears audio.
- [ ] Employer clicks again to unmute. Candidate hears audio again.
- [ ] Candidate toggles camera off and on. The local camera preview reflects the change.

### 7 — Candidate screen sharing

- [ ] Candidate clicks the screen-sharing button (monitor icon).
- [ ] Browser presents a screen-sharing permission dialog. Candidate selects a window or screen.
- [ ] Candidate console shows: `[Viva] Screen track added to PeerConnection — triggering renegotiation offer` and `[Viva] Renegotiation offer sent after adding screen track`.
- [ ] Employer console shows renegotiation offer received and answer sent.
- [ ] Employer console shows: `[Viva] ontrack fired — kind: video` a second time, and `[Viva] Remote screen-share stream attached to screenShareRef (employer)`.
- [ ] Employer UI: the "Screen" panel (small video element, labelled "Screen") shows the candidate's actual shared screen content.
- [ ] Employer UI shows the screen panel is active (not "(stopped)").
- [ ] When the candidate stops screen sharing (closes the browser's screen-share indicator bar), employer console shows `screen_share_stopped` control message, the employer's screen panel disappears or shows "(stopped)".

### 8 — Shared interview timer

- [ ] Note the time when the employer first opened the room (this sets `started_at` on the backend session).
- [ ] After the candidate joins 30+ seconds later, verify that the candidate's timer shows approximately the same elapsed time as the employer's (within 2 seconds).
- [ ] Both consoles show: `[Viva] Timer synced to server start time, elapsed: Xs`.
- [ ] The `peer_joined` message payload contains `interview_start_time`.
- [ ] Both timers count up at the same rate from the same origin.

### 9 — Reconnection

- [ ] Candidate refreshes the page (F5) while the interview is active.
- [ ] Candidate console shows WebSocket reconnecting.
- [ ] Employer UI shows "Peer disconnected" toast briefly.
- [ ] After candidate reconnects, employer receives `peer_joined` again.
- [ ] Employer re-initiates offer; both sides re-establish video within ~5 seconds.
- [ ] The interview is NOT re-created as a new session. The session ID in the console is the same.
- [ ] The candidate's timer re-syncs to the server start time (not reset to 0).

### 10 — Leaving the interview

- [ ] Employer clicks "End Interview". Both UIs return to the previous screen.
- [ ] Backend log shows: `[Viva] Session N ended by employer`.
- [ ] The candidate receives a "Interview ended" toast and is returned to the My Interviews screen.
- [ ] Camera and microphone are released (browser permission indicator disappears).

---

## Security and Privacy Checks

- [ ] A third logged-in user attempting to open `/viva/ws/{session_id}?token=...` with a valid token for a DIFFERENT session receives close code 4001.
- [ ] An unauthenticated user (no cookie) calling `GET /viva/ws-token/{session_id}` receives 401.
- [ ] WebSocket messages from room N are not visible in room M (verify via backend logs — no cross-room relay).

---

## What Was Fixed (Summary)

| Issue | Root Cause | Fix Applied |
|-------|-----------|-------------|
| RC-1 | Employer offer sent before candidate in room; dropped silently | Backend buffers `pending_offer` and `pending_ice`; flushes when second peer joins |
| RC-1 | Employer sends offer on `ws.onopen` before peer is in room | Frontend: offer now sent only on `peer_joined` |
| RC-2 | Screen share tracks added in `init()` before negotiation, no renegotiation | Removed screen share from `init()`; `startScreenShare` calls `addTrack` + creates new renegotiation offer |
| RC-2 | Employer `screenShareRef` never wired to incoming screen-share stream | `ontrack` now detects second distinct stream by stream ID and routes to `screenShareRef` |
| RC-3 | `setLocalDescription` not awaited before SDP sent | Fixed in `initiateOffer()` with proper `await` |
| RC-4 | ICE candidates silently dropped before remote description set | `iceCandidateBuffer` ref + `flushIceCandidates()` called after every `setRemoteDescription` |
| RC-5 | Offer/answer role guards prevented renegotiation | Removed `&& !isEmployer` from offer handler; removed `&& isEmployer` from answer handler |
| RC-7 | `connected` state driven by `peer_joined` not WebRTC state | Replaced with granular `connStatus` string; overlay driven by actual `remoteVideoReceived` state |
| RC-8 | Timer starts from 0 independently on each client | Timer synced from `session.started_at` on `ws.onopen` and again on `peer_joined` |
| Backend | `peer_joined` only sent to existing peer, not to newly connected participant | Backend now also sends `peer_joined(role=peer)` back to the newly connected participant |
| Backend | No logging | Added `logger.info` throughout signaling relay |
| Backend | `candidate_response` missing from sessions list | Added to `get_sessions` serialization |
