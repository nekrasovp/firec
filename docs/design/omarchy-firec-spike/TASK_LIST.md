# firec Omarchy 4.6 spike task list

Source design: [TECH_DESIGN.md](TECH_DESIGN.md)
Execution rule: no external publication, idle takeover, tag or push without a
separate owner decision.

## Completed locally

- [x] **T001 — Pin host contracts and competing implementations**
  - Evidence: exact SHAs for firec, Omarchy `quattro`, stock screensaver and an
    accepted marketplace plugin are recorded in the design.
  - Acceptance: confirms no stock executable-provider hook and host ownership
    of idle/lock/wake.

- [x] **T002 — Define the minimal renderer boundary**
  - Dependency: T001.
  - Deliverable: protocol-v1 JSONL frame envelope, bounded geometry/FPS/size,
    explicit process ownership and failure semantics.
  - Acceptance: no host policy crosses into firec; no duplicate fireplace.

- [x] **T003 — Implement the standard-library PTY bridge**
  - Dependency: T002.
  - Deliverable: `contrib/omarchy/firec_bridge.py`.
  - Acceptance: invokes `fire --shellsaver` without a shell; parses firec ANSI;
    rate-limits frames; terminates and reaps the firec process group.

- [x] **T004 — Implement the Omarchy service-plugin prototype**
  - Dependency: T002, T003.
  - Deliverables: repository-root schema-v1 manifest, nested `Service.qml`,
    local usage notes.
  - Acceptance: manual IPC; one layer surface per output; bounded Canvas input;
    input dismissal; no writes to Omarchy config; no stock process manipulation.

- [x] **T005 — Add automated bridge and package checks**
  - Dependency: T003.
  - Deliverable: `tests/test_omarchy_bridge.py`, Make targets.
  - Acceptance: parser colour/cursor tests, live canonical frames, monitoring
    exclusion, timeout/SIGTERM child cleanup, missing-binary failure, manifest
    validation.

- [x] **T006 — Document architecture and decision boundaries**
  - Dependency: T001–T005.
  - Deliverables: `TECH_DESIGN.md`, this task list.
  - Acceptance: requirements, alternatives, threats, resource limits, rollout,
    rollback and scope boundaries are explicit.

- [x] **T007 — Add the reproducible Docker compatibility gate**
  - Dependency: T003, T004, T005.
  - Deliverables: digest-pinned Arch Dockerfile, checksum-pinned Omarchy
    validator, local Make target and required CI job.
  - Acceptance: build with warnings as errors; bridge/parser/lifecycle tests;
    official manifest validation; non-root test container with an init/reaper,
    no network, capabilities or writable root filesystem.

## Deferred product/distribution work

- [ ] **T010 — Design opt-in idle takeover**
  - Status: out of current scope; requires a new explicit decision.
  - Required tests: host inhibitor/stay-awake behavior, stock fallback on every
    startup failure, user return during launch grace, lock deadline while firec
    is visible, suspend/resume and session-lock transitions.
  - Guardrail: Omarchy remains the authority; the plugin must not emulate lock.

- [x] **T011 — Choose production packaging/repository topology**
  - Dependency: T007.
  - Decision: keep the current `firec` repository canonical; place
    `manifest.json` at its root and retain QML/bridge under `contrib/omarchy`.
  - Acceptance: Docker validates the clean-checkout root before compilation;
    missing `fire` fails before surface mapping; no install hook or download is
    introduced.

- [ ] **T012 — Prepare marketplace/upstream submission**
  - Dependency: T011 and explicit owner authorization.
  - Deliverables: security/provenance notes and deterministic commit pin.
  - Out of scope until authorized: public repository creation, marketplace issue,
    Omarchy PR, tag or release.

- [ ] **T013 — Reuse the accepted boundary for mandalac**
  - Dependency: T007 and a separate mandalac scope decision.
  - Acceptance: shared lifecycle/protocol where useful, renderer remains the
    canonical mandalac executable, no copy-pasted host policy.
