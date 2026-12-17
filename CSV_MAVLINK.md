# Cybersecurity in Smart Vehicles — tasks

MAVLink 2 signing case study, ArduPilot SITL experiments, paper, slides and course preparation.

**Status key:** `[ ]` pending; `[x]` completed only after verification. Each item records its addition date, completion date and evidence. A blank completion date means the work has not been verified as complete. These files are working notes on a separate branch, not public project presentation pages.

## 9. Cybersecurity in Smart Vehicles — MAVLink signing and exam

- [x] Prepared an IEEE-style report draft and a presentation draft for the ArduPilot SITL/MAVLink 2 signing case study.  
  _Recorded as complete by: 2026-12-17 · Exact completion date: verify against linked evidence_
- [x] Recorded four 30-second passive monitoring runs (204 messages total), a signed HEARTBEAT tag recomputation, wrong-key/tamper checks, and a read-only request comparison. These support the stated experimental scope, not full receiver replay/command authorization.  
  _Recorded as complete by: 2026-12-17 · Exact completion date: verify against linked evidence_
- [ ] Review the report against original logs and source citations; resolve the single observed unsigned MAVLink 1 frame and avoid assigning unproven cause to missing unsigned replies.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] If required/feasible, strengthen controlled tests for receiver-side replay, authorized versus unauthorized requests, active injection and multi-client controls in SITL. Keep all simulated; document every setup.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Finalize the 1–4-page IEEE paper and 10–15-slide presentation according to the lecturer's exact rubric and deadline; verify submission and prepare the oral demo/Q&A.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Review course exam material and laboratory procedures: secret-key encryption, ECB/CBC and error propagation, IV/randomness, Padding Oracle, hash/MAC, AUTOSAR Classic/Adaptive and SecOC, CAN security and related threat models.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_
- [ ] Check course portal for the current Week 14 project deadline, lab/exam dates and any outstanding submissions. Prior study sheets are learning aids, not proof of an assessed deliverable.  
  _Added: 2026-12-17 · Completed: — · Evidence: —_