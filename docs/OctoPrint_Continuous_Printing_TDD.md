# OctoPrint_Continuous_Printing

> **v0.1.0-alpha status:** The current plugin generates unified G-code for the manual fabric workflow and has a reported physical proof of concept. See the [milestone](milestones/v0.1.0-alpha.md) and [architecture](architecture.md). The original design and dated amendments below are historical; references to an offline-only prototype or unimplemented functionality describe earlier milestones.

> **Approved amendment — 2026-11-25:** We accept the conditional, non-executable Continuous Job IR as the authoritative v0.0.1 offline artifact. The amendment in §16 takes precedence where the original text calls for executable combined G-code or resolved physical transitions at the backbone gate. The original requirements remain applicable at the destination milestones specified there; safety preflight is not waived. v0.0.1 is complete under the amended offline criteria, subject to the evidence and limitations in the compliance matrix.
## Technical Design Document (TDD)

**Multi-segment print manager** · Beyond the limits of the build plate.  
**Document:** 0.1.0-draft | **Target prototype:** 0.0.1 | **Status:** Proposed, not implemented  
**Audience:** Contributors | **Language:** English for code, documentation and UI defaults

---

## 1. Product vision

OctoPrint_Continuous_Printing (OCP) enables continuous, manually assisted manufacturing on a conventional Cartesian FDM printer by compiling independently sliced G-code segments into a single host-managed print job. The material substrate is advanced manually between segments while the printer retains its coordinate system and calibrated state.

The initial real-world use case is a PETG belt printed onto a continuous fabric substrate, with optional embedded magnets. The substrate provides continuity across segments; direct PETG-to-PETG bonding is a separate, explicitly engineered seam option, not a guaranteed consequence of merging G-code.

Future versions may drive a motorized transport mechanism using an Arduino Uno, Raspberry Pi, servos for clamping, and suitable motors or encoders for measured advancement. The first release must not depend on any of that hardware.

### 1.1 Goals

- Accept two or more independently sliced G-code files in user-defined order; preserve originals byte-for-byte.
- Compile one deterministic, inspectable G-code artifact plus a versioned job manifest and validation report.
- Perform startup, homing, initial leveling where configured, wiping and priming only once in a successful uninterrupted job.
- Repeat an alignment, base-print, insertion-pause and overprint sequence for every segment; request repositioning only between segments.
- Maintain printer state safely across segment boundaries and manual pauses.
- Display segment thumbnails, phase, instructions, segment/global progress and actionable pause states in OctoPrint; optionally bridge to LCD_E3V3SE.
- Target OctoPrint 1.11.x and 2.0.x using documented interfaces; verify against both rather than assuming compatibility.
- Keep the core independent from OctoPrint, firmware-specific LCD commands and transport hardware.

### 1.2 Non-goals (initial release)

No firmware changes, automatic CAD splitting, automatic seam design, arbitrary G-code dialect support, on-the-fly geometric transformations, belt-printer kinematics, automatic transport, machine vision, power-loss resume, cloud services, or dependency on another plugin. No claim of unattended or autonomous operation. SD-card printing is unsupported for compiled jobs containing host directives. Multi-tool, tool changing, volumetric extrusion and unusual coordinate systems are initially outside the supported profile.

### 1.3 Design principles

Universal where safely possible; fail closed where unsupported. Non-destructive input processing. Explicit state ownership. Offline-first. Testable pure core. Minimal dependencies. No private OctoPrint internals when public APIs suffice. Safety and reproducibility take priority over accepting every slicer output.

## 2. Baseline and assumptions

Reference hardware: Ender-3 V3 SE, 220 × 220 × 250 mm nominal build volume, custom Marlin host-oriented firmware, OctoPrint on Raspberry Pi 3B+, PETG and fabric, optional magnets. Actual printable boundaries, parking position, bed travel clearances and temperature limits must come from a validated machine profile. Proposed initial segment length of 160–180 mm is illustrative only.

Reference slicers: OrcaSlicer first; Bambu Studio only for conventional compatible printer profiles, not proprietary Bambu printer commands. Initial firmware profile: Marlin-compatible single-extruder Cartesian machine, XYZ absolute and configurable supported E mode. Validate other printers later. No real input files or firmware/plugin repositories have been inspected for this TDD; integration details remain to be verified against source.

## 3. Operator workflow

1. Slice each segment separately using a common machine/material profile. Design segment entry/exit references and insertion pockets in CAD. Export G-code with thumbnails when available.
2. In OCP, select local files, reorder, assign insertion layer(s), advancement distance per boundary, alignment strategy, parking profile and optional magnet instructions. Defaults may be inherited but remain explicit in the manifest.
3. Analyze files; show unsupported commands, layer boundaries, geometry envelopes, temperatures, coordinate/extrusion states, thumbnails and seam assumptions. Resolve all blocking findings.
4. Compile and preview a new immutable job. Operator approves the plan and selects Print. Compilation must never start motion automatically.
5. Run startup once. For each segment, execute A → B → C → D as defined below.
6. Between segments, park, wait for physical repositioning and confirmation, then execute the next segment. At the final segment, execute shutdown once and notify completion.

### 3.1 A/B/C/D contract

| Phase | Behavior | Exit condition |
|---|---|---|
| A ALIGNMENT | Provide physical alignment references and, if explicitly configured, print sacrificial PETG fiducials in a reserved safe region. Dry alignment moves are allowed only if validated. | References established; optional alignment confirmation received. |
| B BASE_PRINT | Print the pre-insertion portion, initially through completion of the first layer by default. | All base moves physically completed. |
| C INSERTION_PAUSE | Retract if appropriate, safely lift/park, show instructions, allow fabric/magnet placement, wait for explicit confirmation. | User confirms placement; machine and thermal state valid. |
| D OVERPRINT | Restore print state, return through a collision-aware path and print the remaining portion. | Segment completed and movement barrier acknowledged. |
| REPOSITION | For non-final segments only, park; operator releases finished portion, advances fabric by configured distance, aligns seam and secures substrate. | Explicit confirmation and verified/attested alignment. |

Critical mechanical detail: after repositioning, the next base layer must be deposited onto an exposed printable bed area, not accidentally onto the previously printed piece or fabric unless a separate validated process deliberately supports that. The operator must be able to fold/lift the loose fabric safely during B, then lay it down during C without shifting the finished segment. Repositioning and insertion are distinct operations. If physical feasibility is not demonstrated, block production use.

If a single pause cannot serve both fabric placement and magnet insertion (e.g. the pocket is formed at a later layer), allow additional configured insertion checkpoints in later versions. The baseline supports one required insertion checkpoint per segment, default after layer 1, with clear rejection when no suitable boundary exists.

## 4. Architecture

```mermaid
flowchart TD
 UI[OctoPrint UI] --> API[API and permissions adapter]
 API --> S[Job service]
 S --> P[Pure G-code parser and state tracker]
 P --> V[Validator and profile policy]
 V --> C[Deterministic compiler]
 C --> A[Compiled artifact and manifest]
 A --> O[OctoPrint print adapter]
 O --> R[Runtime coordinator / state machine]
 R --> Q[Barrier and pause coordinator]
 Q --> O
 R --> T[Material transport interface]
 R --> L[Display interface]
 T --> M[Manual transport]
 L --> W[Web UI and optional LCD bridge]
 O --> F[Printer firmware]
```

### 4.1 Repository layout (proposed)

```text
OctoPrint_Continuous_Printing/
  README.md
  LICENSE                         # select a license before release
  pyproject.toml / setup.py       # follow verified OctoPrint packaging conventions
  docs/
    TDD.md
    gcode-spec.md
    compatibility.md
  octoprint_continuous_printing/
    __init__.py                   # minimal plugin registration and adapters
    core/
      models.py                   # typed job, segment, phase, state, diagnostics
      parser.py                   # tokenizer, comments, command records
      modal_state.py              # XYZ/E modes, positions, offsets, extrusion
      layer_detection.py          # slicer adapters
      validator.py                # rules and fail-closed policy
      compiler.py                 # composition and checkpoints
      manifest.py                 # schemas, versioning, hashes
      profiles.py                 # machine and dialect capabilities
      errors.py
    runtime/
      coordinator.py              # event-driven lifecycle
      state_machine.py            # pure transition rules
      pause_manager.py            # barriers, park/resume orchestration
      transport.py                # abstract port
      manual_transport.py
      display.py                  # display port, no LCD dependency
    integrations/
      octoprint_adapter.py
      lcd_e3v3se.py               # optional, feature-gated
    api.py
    static/js/continuous_printing.js
    static/css/continuous_printing.css
    templates/
    translations/
  tests/
    unit/
    integration/
    fixtures/gcode/
    golden/
  .github/workflows/
```

Pure core must not import OctoPrint or perform serial I/O. Runtime policy must not depend on Flask request context. External adapters must not mutate compiler state. Use explicit dependencies, typed data structures, immutable compile inputs, and one serialized runtime event owner. Avoid creating empty modules solely to match the tree: introduce them when their responsibilities are implemented.

### 4.2 Component contracts

| Component | Responsibility | Must not do |
|---|---|---|
| Parser | Lossless line representation; commands, params, comments, metadata and source positions | Send commands or silently discard unknown syntax |
| Modal state tracker | Model XYZ/E mode, coordinates, offsets, feedrate, relevant settings, uncertainty | Assume unknown state is safe |
| Slicer adapter | Discover startup/body/shutdown and layer/insertion boundaries | Trust comments without cross-checking motion |
| Validator | Validate profile, envelopes, boundary states, command policy and checkpoints | Modify source or start printing |
| Compiler | Produce normalized artifact and source map, deterministic checkpoints | Guess unsupported semantics |
| Job service | Manage files, manifests, integrity, lifecycle | Bypass permission checks |
| Runtime coordinator | Consume events, manage phases, enforce state transitions | Inject arbitrary user commands |
| Pause manager | Drain moves, park, thermal wait, restore, resume | Race with global pause scripts |
| Material transport | Request/confirm advancement via interchangeable driver | Own print lifecycle or independently resume |
| Display adapter | Render snapshots and submit authenticated/validated user intent | Own authoritative state or directly move printer |

### 4.3 Transport interface (future-proof, nonblocking)

```python
class MaterialTransport(Protocol):
    def request_advance(self, request: AdvanceRequest) -> None: ...
    def confirm_alignment(self, request_id: str, evidence: AlignmentEvidence) -> None: ...
    def status(self, request_id: str) -> TransportStatus: ...
    def abort(self, request_id: str) -> None: ...
```

ManualTransport emits instructions and awaits explicit confirmation. Future ArduinoTransport or RaspberryPiTransport may provide measured position, clamp states, encoder feedback and fault events. An acknowledged motor command is not proof of material alignment. No transport callback may resume the printer directly; only the coordinator can authorize resumption. Distances may vary per segment boundary. No hardware implementation in 0.0.1.

## 5. Runtime state machine

```mermaid
stateDiagram-v2
 [*] --> IDLE
 IDLE --> VALIDATING
 VALIDATING --> READY: valid
 VALIDATING --> INVALID: blocking findings
 INVALID --> VALIDATING: revise
 READY --> INITIALIZING: explicit start
 INITIALIZING --> ALIGNMENT
 ALIGNMENT --> BASE_PRINTING: ready
 BASE_PRINTING --> INSERTION_PAUSE: checkpoint and barrier
 INSERTION_PAUSE --> RESUMING: confirmed and safe
 RESUMING --> OVERPRINTING: restored
 OVERPRINTING --> REPOSITION_PAUSE: more segments
 REPOSITION_PAUSE --> ALIGNMENT: confirmed and safe
 OVERPRINTING --> FINALIZING: last segment
 FINALIZING --> COMPLETE
 COMPLETE --> IDLE
```

Cross-cutting states: `OPERATOR_PAUSED`, `CANCELLING`, `CANCELLED`, `FAULT`, `RECOVERY_REQUIRED`. Any active phase may transition to cancellation/fault as appropriate. External OctoPrint pause must preserve the prior phase and must not be interpreted as insertion/reposition confirmation. Disconnect, reset, thermal fault or lost position invalidates automated continuation. Terminal states require explicit acknowledgement before a new job. No automatic restart after reboot.

### 5.1 Events and invariants

Events: JOB_START, CHECKPOINT_REACHED, BARRIER_CONFIRMED, PARK_CONFIRMED, USER_CONFIRM, USER_PAUSE, USER_RESUME, JOB_CANCEL, DISCONNECT, THERMAL_FAULT, TIMEOUT, SEGMENT_COMPLETE, JOB_COMPLETE. Each event carries job ID and, when applicable, segment ID, checkpoint ID and monotonic sequence. Duplicate events are idempotent; stale confirmations are rejected. Illegal transitions fail closed and are logged. Exactly one active OCP job per printer. A pause is only actionable when motion is stopped and parking is complete. Completion requires firmware/host completion evidence, not merely reaching a byte offset.

## 6. G-code processing specification (baseline)

### 6.1 Pipeline

Read local files with bounded resource usage → parse → classify dialect → discover regions → simulate supported modal state → validate source and segment boundary contracts → generate startup/body/checkpoints/shutdown → simulate and validate compiled output again → write atomically → register artifact and manifest. No source edits. Recompilation is required after any setting change or source hash mismatch.

Initial implementation may require explicit startup/body/shutdown line ranges when the slicer adapter cannot reliably infer them. Never remove lines by searching for generic strings such as `G28` anywhere in the file. Record every removed or rewritten line with its reason and source location. Preserve comments where safe. Reject ambiguous inline commands, unsupported checksums/line numbering and malformed/nonfinite parameters. Treat G-code as untrusted input.

### 6.2 Composition rules

| Region | Policy |
|---|---|
| Startup | One vetted startup, usually sourced from first segment and validated against the common profile. Homing, leveling, temperatures, wiping and prime must remain in intended order. |
| Body | Preserve extrusion geometry and intended layer changes. Restore necessary segment-local settings at validated boundaries. |
| Insertion | Insert checkpoint at completed layer or explicit reviewed source boundary, not in the middle of an extrusion path. |
| Reposition | Insert checkpoint after each non-final body. No intermediate homing, disable motors, shutdown or implicit origin change. |
| Shutdown | One vetted final shutdown; maintain original safety semantics where supported. |

Do not blindly reuse first startup or last shutdown: validate their commands and assumed entry states. Startup may contain a deliberate mesh activation; retain a compatible mesh state across the job. No new G28, G29, motor disable or coordinate-system reset in repeated phases unless separately designed and approved in future profiles.

### 6.3 Modal state and unsupported commands

Track XYZ position and validity, G90/G91, M82/M83 including dialect-specific interactions, G92 E and its logical coordinate, feedrate, extrusion/retraction state, temperatures/targets, fan, flow/speed overrides, acceleration, relevant mesh and tool settings. Distinguish logical coordinates from physical position. G92 E0 does not undo a physical retraction. Normalize extrusion only through an explicitly tested strategy; support one known-safe mode initially if needed. Preserve each source segment's physical extrusion deltas. No blind insertion of G92 XYZ or translation of a model.

Profile-gated motion primitives and commands only. Initially reject or explicitly classify G2/G3 arcs, firmware retract, tool changes, M200 volumetric mode, G53–G59 workspace offsets, custom macros, embedded host directives, emergency/reset commands, EEPROM writes, unknown vendor commands and unsupported motion-affecting settings. Comments and thumbnails are not executable. Use a positive allowlist for compiled executable commands, with diagnostic messages for unsupported commands. M400 is a synchronization primitive, not proof of correct physical alignment.

### 6.4 Layer detection and checkpoints

Support common slicer comments only after verifying real fixtures. Layer numbers are zero/one-based differently across slicers; normalize to human-visible 1-based indices. Do not infer layer boundaries solely from Z changes (Z-hop). Confirm insertion occurs after completed deposition at the specified layer and before subsequent deposition. Reject missing/ambiguous boundaries unless operator supplies a validated explicit checkpoint. Initial target: two segments with one insertion each and one reposition checkpoint.

### 6.5 Example intermediate representation

The following is illustrative pseudocode, not ready-to-print G-code. Host directives and their implementation are subject to verification against documented OctoPrint APIs.

```gcode
; OCP job startup (once)
; validated startup commands
@OCP_SEGMENT 1
@OCP_ALIGN 1
; validated segment 1 base moves
@OCP_CHECKPOINT insert_1
; validated segment 1 overprint moves
@OCP_CHECKPOINT reposition_1
@OCP_SEGMENT 2
@OCP_ALIGN 2
; validated segment 2 base moves
@OCP_CHECKPOINT insert_2
; validated segment 2 overprint moves
; validated final shutdown (once)
```

Never send `@OCP_*` to firmware. The runtime must recognize only directives associated with a verified active manifest; reject foreign or forged directives. Runtime streaming is deferred until reliable checkpoint gating is proven. For 0.0.1, generated checkpoint markers may be non-executable comments and the artifact must be clearly marked compile-only and not offered for live print.

### 6.6 Checkpoint ordering and OctoPrint integration

The central integration risk is lookahead: a queued pause or a G-code marker alone may not stop commands already buffered by the host or firmware. Verify the available public hooks for host directives, queue/sending/sent/received phases, printer pause/resume, callbacks and file registration separately for both OctoPrint versions. Do not assume a hook can block streaming or that a generic `ok` corresponds to a particular command.

Required runtime behavior: gate subsequent body commands before the boundary is crossed; drain previous movements using a correlated M400 barrier or documented equivalent; complete safe park; publish actionable pause; await explicit confirmation; restore state; release the gate only after restoration. No blocking wait in serial communication callbacks. Use asynchronous event coordination and bounded timeouts. If public APIs cannot guarantee no post-boundary command leakage, do not enable live printing until an alternative supported design is proven. Tests must demonstrate the property under queue pressure, delayed acknowledgments, resend and cancellation. Prevent double parking/resume from global OctoPrint scripts; detect incompatible configuration and block with instructions rather than silently modifying global settings.

## 7. Safety and mechanical constraints

### 7.1 Preflight hard failures

- Unknown XYZ position, unsupported coordinate/extrusion modes, incompatible machine profiles, out-of-envelope moves or unsafe park/return path.
- Temperature settings outside configured printer/material limits, incompatible leveling assumptions, missing insertion checkpoints or contradictory segment instructions.
- Material advance not specified/invalid for non-final boundaries; unverified fixture envelope where collision risk exists.
- Input mutation, manifest mismatch, unsupported commands or incomplete simulation; conflicting pause handlers for live mode.
- Any requested movement that depends on an unmodeled region must remain blocked until the operator supplies a conservative validated envelope.

### 7.2 Pause/resume policy

Park away from fabric, magnets, clamps and previously printed pieces. Use profile-defined safe Z and XY corridor; verify full swept path, not just endpoints, including moving bed and carriage. Respect Z limits and avoid lowering the nozzle until the safe return position. Keep motors energized during supported pauses; detect/configure timeout policies without disabling firmware safety protections. Never assume a stationary motor guarantees unchanged physical position. Do not issue automatic rehome after substrate insertion. Record print temperature, E state, fans and relevant modal settings; configure standby temperature and maximum pause duration with operator-approved limits. Maintain bed temperature only while safe and supervised. Resume only when temperature is ready and position remains trusted; purge/retract restoration must be validated. On excessive dwell, power loss, lost steps or thermal fault, enter recovery-required or cancel according to documented safe policy; no automatic continuation.

Never override thermal runaway, endstops or firmware safeguards. Cancel should use documented OctoPrint cancellation behavior and a validated safe shutdown; when position is unknown do not blindly park. Operator must keep hands clear during movement and confirm that hands, tools and loose fabric are clear before resume. No automatic restart after fault.

### 7.3 Fabric, magnets and seam

Use a stable, nonstretching alignment guide, controlled tension and heat-compatible fabric. Verify fabric thickness and nozzle clearance experimentally. Magnets must fit recessed pockets below the upcoming nozzle path and be rated for actual processing temperature; avoid loose magnets near steel surfaces and hotend. Check that finished material can leave the moving bed without snagging the frame, cables or rollers. Prefer substrate continuity for the first test. Direct PETG seam requires CAD-designed interlock/overlap and verified clearance/adhesion; do not assume molten PETG bonds reliably to a cooled edge. Optional fiducials must be removable, outside model deposition paths and not collide with clamps. Manual confirmation is an attestation, not measured proof.

## 8. Data model and persistence

Versioned JSON manifest; immutable plan separate from mutable runtime journal. SHA-256 binds source and compiled artifacts. Store only relative controlled file references; sanitize filenames and prevent traversal. Example values below are illustrative, not hardware defaults.

```json
{
  "schema_version": 1,
  "job_id": "example-job",
  "profile_id": "marlin-cartesian-example",
  "mode": "manual",
  "segments": [
    {"id": "s1", "source": "belt_start.gcode", "sha256": "<computed>",
     "insertion_after_layer": 1, "advance_after_mm": 180,
     "thumbnail": null, "alignment_strategy": "physical_guide"},
    {"id": "s2", "source": "belt_end.gcode", "sha256": "<computed>",
     "insertion_after_layer": 1, "advance_after_mm": null,
     "thumbnail": null, "alignment_strategy": "physical_guide"}
  ],
  "compiled": {"path": "<generated>", "sha256": "<computed>"},
  "live_print_approved": false
}
```

Additional fields: compiler version, machine envelope and profile snapshot/hash, source ranges, layer counts, motion bounding boxes, estimated durations, checkpoint IDs and instruction text, thermal/parking policy, seam metadata, validation findings, source map and thumbnails with bounded size. Runtime journal stores job ID, phase, current segment/checkpoint, monotonic event sequence, timestamps, confirmation record and terminal status. Atomic writes and schema validation. Journaling supports diagnosis, not power-loss resume. Retention/cleanup must never remove an active job. Do not log arbitrary file contents or secrets.

## 9. OctoPrint interface and API

Target plugin tab with infinity logo (green), title `Continuous Printing`, subtitle `Multi-segment print manager`. English default strings, localization-ready. Optional Spanish/Russian later. Design language should complement LCD_E3V3SE but not require its theme.

Workflow views: queue builder (local file picker, drag/reorder, thumbnails); per-segment setup (insertion layer, advancement, instructions); machine/thermal/park configuration; validation report with source line references; compiled artifact preview/download; live phase panel with segment/global progress; distinct Insert / Reposition confirmation buttons; cancellation/fault panel. Show estimated print time separately from unpredictable manual pause duration. Segment/global progress derived from verified body progress, not a simple average of unequal segment percentages. Missing thumbnails use a placeholder.

Proposed conceptual endpoints, to be mapped to verified OctoPrint APIs: list/analyze files, compile plan, retrieve validation/artifact, query active runtime, confirm checkpoint, cancel job. Use OctoPrint authentication, permissions and CSRF protections. Mutations require appropriate operator/control permission; reading files respects file permissions. Validate payloads server-side, require matching job/checkpoint IDs, reject stale requests with conflict response. No generic arbitrary G-code endpoint. UI state is a projection of server truth. Reconnecting clients receive snapshot plus later events; no action inferred from a refresh.

## 10. LCD_E3V3SE integration (optional)

Reuse the existing display transport rather than reimplementing thumbnail encoders. Prior work indicates M9001 v2 and compatibility across OctoPrint versions, but actual available APIs, protocol, buffering and LCD encoder callbacks require source review. Provide a DisplayPort that consumes immutable DisplaySnapshot objects. Default WebDisplay always works; optional LCD bridge discovers capability and degrades gracefully if absent. No direct serial ownership by two plugins; establish display arbitration and suppress conflicting whole-job thumbnails during an active OCP session, only if supported through agreed integration interfaces.

| Screen | Contents |
|---|---|
| Printing | Current thumbnail, segment N/M, local layers, local and overall progress, temperatures/ETA if available |
| Insert fabric | Current thumbnail, clear fabric/magnet instructions, checkpoint state, continue/cancel affordance |
| Reposition | Finished/current and next segment identifiers, next thumbnail if feasible, advancement in mm, align/secure prompt |
| Fault | Reason, safe operator action, no unsafe continue |
| Complete | Completed segments and final job status |

Throttle display updates, prioritize pause/fault notifications and avoid injecting bulk thumbnail transfers into motion-critical periods. No assumption that display button events can reach host; first use web confirmation, then validate LCD encoder return path. If encoder confirmation requires firmware changes, defer it; display-only integration remains valid. Optional integration must never block or implicitly resume the printer.

## 11. Quality strategy and acceptance tests

### 11.1 Automated tests

- Parser fixtures: comments, CRLF, whitespace, malformed/nonfinite numbers, duplicate parameters, thumbnails, unsupported commands, hostile filenames and source directives.
- Layer fixtures: Orca/Bambu variants, Z-hop, missing labels, 1-based/0-based markers, first-layer differences and missing checkpoint.
- Modal fixtures: absolute/relative E, G92 E, retraction across boundary, G90/G91 interactions; compare simulated extrusion deltas with source; reject unsupported modes.
- Golden compiler fixtures: two and three segments; exactly one startup/shutdown, N insertions, N−1 reposition markers, correct order; no unintended G28, heater shutdown or motor disable in body; source bytes unchanged, deterministic output and source map.
- Validator: bad envelope, unknown state, mismatched profiles, invalid thermal values, missing park path, hash mismatch and unsupported commands; errors prevent live readiness.
- State machine: valid and invalid transitions, duplicate events, stale confirmations, external pause, cancel in each phase, timeout, disconnect and restart recovery.
- Integration mock: deliberately buffered commands, delayed barrier, resend, concurrent clients, conflicting pause scripts, no post-checkpoint transmission before confirmation and restoration.
- UI/API: unauthorized requests rejected, stale checkpoint conflicts, immutable source files, safe handling of untrusted filenames/metadata; missing optional LCD bridge does not affect core.
- CI: supported Python versions determined from verified OctoPrint requirements; run core tests and lint/type checks; integration matrix for 1.11.x/2.0.x when installed/testable. Do not claim compatibility solely from mocked tests.

### 11.2 Physical validation ladder (later, supervised)

1. Review compiled output offline and visualize paths; no printer connection required.
2. Controlled motion-only dry run with separate reviewed non-extruding test artifact, no fabric/magnets; verify barriers, safe park and coordinates.
3. Two small ordinary PETG test segments without inserts; verify state restoration and safe movement.
4. Two short PETG segments on sacrificial fabric, without magnets; measure alignment error, inspect adhesion and clearances.
5. Add compatible magnets in validated pockets, test seam and repeatability; then try belt geometry and more segments.

Pass criteria: one homing and wiping in normal successful job, two insertion checkpoints, one reposition checkpoint, no intermediate shutdown or disable, no unintended extrusion/motion, no collision, correct final shutdown; repeatability and alignment tolerance measured against CAD-defined tolerance, not invented here. Fault/cancel tests must be safe; do not deliberately provoke thermal faults on a live hot printer. Simulate fault events first.

## 12. Development roadmap and gates

| Milestone | Scope | Exit gate |
|---|---|---|
| 0.0.1 Backbone — complete | Offline parser, conditional analysis, deterministic non-executable IR, manifest, report, synthetic fixtures and CLI | Amended §16 offline criteria pass; no machine I/O or live readiness |
| 0.0.2 Runtime — in progress | Simulation coordinator, state machine, barriers, pause/cancel, ManualTransport and simulated printer execution | Complete command-level restoration and host queue-gating assessment; no live host adapter until queue gating is proven; physical tests belong to 0.1.0 |
| 0.0.3 Alignment | Per-boundary displacement, anchors, seam and transition geometry, obstacles and clearance validation | Reviewed geometric models and simulated clearance validation; physical tests belong to 0.1.0 |
| 0.0.4 UX | Full queue builder, preview, phase/progress, translations framework | Operator can complete workflow without editing G-code manually |
| 0.0.5 LCD | Optional LCD_E3V3SE bridge, thumbnails and pause screens | Both target OctoPrint versions tested; graceful absence; no serial interference |
| 0.1.0 MVP | Integrated manual assisted printing | Reproducible documented physical test and compatibility matrix |
| Future II | Motorized transport via Arduino/Raspberry Pi; measured advancement, clamps | Separate hardware safety review and feedback verification |
| Future III | Vision-assisted alignment, camera and calibration | Measured alignment confidence; manual fallback |
| Future IV | Higher autonomy | Separate safety case; no assumption that insertion becomes automated |

## 13. Initial Codex work package

Implement only milestone 0.0.1. First inspect the repository and relevant installed OctoPrint packaging/API documentation. If empty, initialize a minimal installable plugin scaffold; if populated, preserve existing work and adapt layout. Do not alter any other repositories, firmware or global OctoPrint configuration. No direct pushes, releases, external downloads of untrusted code, or hardware execution without explicit authorization. Use a feature branch if repository policy permits; do not overwrite unrelated changes.

Deliver in small reviewable increments:

1. Architecture/assumption audit; identify supported commands and intentionally rejected cases. Add this TDD under docs and record deviations in an ADR or implementation notes.
2. Package scaffold, plugin metadata, test configuration, and minimal plugin tab or offline entry point. Determine actual packaging and Python compatibility from official OctoPrint references.
3. Typed models, machine profile, parser and supported modal-state simulation. Add tests before broadening command support.
4. Layer boundary detection and source region classifier. Provide explicit ranges for fixtures when auto-detection is ambiguous.
5. Validator and deterministic two-segment compiler, diagnostics/source map, schema-versioned manifest, artifact integrity. Output compile-only artifact with prominent warning and inert checkpoint markers; do not register it as printable in OctoPrint.
6. Synthetic golden fixtures and negative tests. Add CI if compatible with existing repo policy. Document commands to run tests locally, supported/rejected commands and limitations.
7. Report changed files, implementation decisions, actual test results, unresolved blockers, compatibility evidence and proposed next work. Do not mark physical tests or real integration complete unless performed.

Definition of done: original sources remain unchanged; two synthetic independently sliced segments compile deterministically; exactly one startup/shutdown, two insertion markers and one reposition marker; unsupported commands and ambiguous boundaries block compilation; extrusion deltas and coordinate modes are verified for supported fixtures; no runtime sends G-code or starts prints; core works without OctoPrint installed; test suite passes in the actual available environment. The amended §16 governs this historical definition; live printing requires later runtime, geometry and physical validation gates.

## 14. Risks and open decisions

| Risk / decision | Mitigation |
|---|---|
| Host queue leaks moves past pause | Blocking integration gate; review actual APIs and traces |
| Input dialect / startup ambiguity | Strict profile, fixtures, explicit ranges, fail closed |
| Physical interference from fabric / prior segment | CAD fixture and moving-bed clearance review; supervised tests |
| Direct plastic seam vs fabric continuity | Default fabric continuity; select seam design |
| Insertion layer / magnet timing | Per-segment explicit checkpoint; additional pause support later |
| Standby temp, dwell, park position | Configure from tested machine/material setup, no universal defaults |
| LCD encoder and arbitration | Inspect LCD_E3V3SE source, confirm capabilities; web fallback |
| Licensing, exact repo setup, Python matrix | Project approval and verified packaging/API research |
| Future motors / servos / Raspberry model | Hardware inventory and measured design before implementation |

## 15. Reference entry points for implementation verification

These are documentation entry points, not claims that their APIs have been verified in this design session:

- OctoPrint developer documentation: https://docs.octoprint.org/en/master/plugins/index.html
- OctoPrint project: https://github.com/OctoPrint/OctoPrint
- Marlin G-code documentation: https://marlinfw.org/meta/gcode/

Use version-specific documentation/source for both target OctoPrint versions. Record exact versions and API references in implementation notes.

---

**Product identity:** OctoPrint_Continuous_Printing · Multi-segment print manager · ♾


## 16. Approved v0.0.1 amendment and requirement transfers

We approved [ADR 0001](adr/0001-conditional-job-ir.md) on 2026-11-25. This section supersedes conflicting v0.0.1 exit-gate wording in §§6, 7, 11–13, while retaining the original requirements for their stated later milestones. No assumption in an offline artifact authorizes a physical operation.

The authoritative offline deliverable is deterministic structured Continuous Job IR, with a versioned manifest and conditional validation report, preserving original source records and provenance. Executable combined G-code and fully resolved physical transitions are not v0.0.1 requirements. Supported bodies may be analyzed conditionally when their assumptions, source locations, firmware behavior, unresolved states, and execution blockers are explicit. Unsupported or uncertain semantics must not be silently accepted. Manifest integrity and execution eligibility are independent: a valid manifest is not physical clearance or authority to execute. The pre-existing synthetic composer remains a limited compile-only demonstration; it is not the authoritative real-job artifact.

The approved fixed-XY firmware policy retains G17 with an ignored-command warning and preserves the 20 evidenced non-depositing Spiral Z-hop G3 P1 commands, analyzing the actual reference behavior with P ignored and retaining warnings. Extruding arcs, unknown contexts and unresolved safety conditions retain the appropriate blockers. Confirmed configuration is reported reference evidence, not proof of exact binary source revision.

| Requirement retained and transferred | Destination |
| --- | --- |
| Executable state reconciliation, printer queue synchronization, checkpoint gating, pause/resume, manual transport confirmation, host warning handling, runtime enforcement of execution blockers, and simulated printer execution | v0.0.2 runtime and checkpoint engine |
| Per-transition physical fabric displacement, entry/exit anchors, seam geometry, parking coordinates, obstacle envelopes, transition trajectories and clearance validation | v0.0.3 alignment and transition geometry |
| Physical printer testing, actual extrusion/retraction, fabric and magnet insertion, end-to-end collision clearance, continuous fabric printing and final live execution eligibility | v0.1.0 physical MVP validation |

The amended v0.0.1 gate requires source preservation, deterministic real-source IR, manifest and report integrity validation, explicit conditional assumptions and blockers, supported-shape and safety diagnostics, offline regression tests and no machine I/O. Synthetic golden and negative tests remain required and are not waived. Review the [compliance matrix](compliance.md) for remaining coverage limits and [closure record](milestone-v0.0.1.md) for evidence. Backbone feature development is frozen after closure; future work requires explicit authorization for its milestone.


## 17. Runtime simulation update

We have started v0.0.2 with separate runtime lifecycle and manufacturing phase dimensions, a fake host with correlated barriers, manual checkpoint confirmation, a simulation thermal/position policy, versioned events and an atomic journal. The [runtime specification](v0.0.2-runtime.md) defines their scope and remaining acceptance work. No hooks are registered for ordinary OctoPrint jobs, and no live execution is enabled. The fake-host gate does not establish OctoPrint or firmware queue safety. Restricted restoration commands are planned and verified against the existing modal tracker and executed only by the fake host. Actual OctoPrint command-level restoration remains open.


## 18. v0.0.2b restoration and host evidence

We added a restricted restoration planner and a separately authorized fake-host restoration queue. The gate stays closed until a second correlated fake barrier completes and the tracked state matches the contract. The planner blocks unknown or changed physical state, unsupported firmware semantics and live execution; G92 E never implies physical retract or unretract. Virtual-printer tests exercise ordinary print, pause, resume and cancel on both supported OctoPrint versions. The [review](v0.0.2b-review.md) records their limits: public API evidence has not established correlated motion-drain ownership in the presence of concurrent commands and resends, so the real host adapter remains disabled and v0.0.2 remains open.

## 19. v0.0.2c host gating spike

We tested consolidated checkpoint directives, controlled block admission and a test-only hybrid hook on OctoPrint 1.11.2 and 2.0.1 with virtual printers. The [spike report](v0.0.2c-host-spike.md) records the queue traces, replayed marker, untagged resend, competing sources, emergency force-send path and performance limits. [ADR 0002](adr/0002-host-admission-and-barriers.md) proposes bounded runtime-controlled admission as the starting point, subject to a supported ownership and replay-safe barrier proof. No real host adapter is enabled; v0.0.2 and all physical execution blockers remain open.


## 20. v0.0.2d identifiable barriers and ownership

Controlled block admission is selected as the primary runtime architecture. Session ownership and replay-safe barrier correlation are independent outstanding requirements. The [M400/M118 and ownership review](v0.0.2d-barriers-and-ownership.md) documents reference firmware semantics, virtual experiments, external-command policy and the reasons a matching marker is not sufficient. The experimental nonce guard is test-only. The host adapter remains disabled; v0.0.2 and all physical execution blockers remain open.

## 21. Ordinary-file workflow decision

This section supersedes the earlier runtime-gating and ownership acceptance criteria. The simulation-focused v0.0.2 work is closed as research, and its useful state restoration and tests remain. The product will compile one ordinary OctoPrint job with native pauses, while OctoPrint and Marlin handle normal job execution. We assume supervised operation without conflicting manual movement; this is not exclusive access or safety-rated isolation.

The immediate [unified preview](v0.0.2e-unified-preview.md) is inert and contains proposed source ranges and checkpoint placement. Printable compilation, alignment marks, bounded parking, pause-script compatibility and verified state reconciliation are still open. Physical printing stays blocked pending independent transition and clearance review. The updated [roadmap](v0.0.2-implementation-plan.md) and [ADR 0002](adr/0002-host-admission-and-barriers.md) describe the next work.
