# v0.0.1 compliance and requirement disposition

**v0.1.0-alpha status:** The manual-fabric workflow generated executable jobs and was demonstrated physically on one setup. Native pauses, manual repositioning, global information and optional LCD integration were reported working in that test. Automated tests cover supported scenarios separately; they do not establish universal physical clearance. See the [physical milestone](milestones/v0.1.0-alpha.md). Entries below are historical records of their respective milestones and do not describe the current implementation.

We approved the amendment in [TDD §16](OctoPrint_Continuous_Printing_TDD.md) and [ADR 0001](adr/0001-conditional-job-ir.md). The amended offline acceptance gate is **complete**; this is not live-print approval. Evidence and test commands are in the [closure record](milestone-v0.0.1.md).

| Original or amended requirement | Disposition and evidence |
| --- | --- |
| Offline core, package and CLI; no printer I/O | Met for v0.0.1. The standalone core and non-executable IR CLI run without OctoPrint; plugin discovery was smoke tested on the two combinations in [compatibility](compatibility.md). |
| Parser, source provenance and fail-closed unsupported syntax | Met for the documented supported subset. Source records and exact-byte hashes are preserved; unsupported commands and ambiguous constructs are rejected or explicitly blocked. This is not a general G-code interpreter. |
| Modes, extrusion, temperatures, fans and static geometry | Supported scenarios are tested; physical extrusion, pressure, thermal readiness, mesh, full machine dynamics and collision safety are not established. The legacy synthetic compiler reconciles its supported fixtures; real inter-segment state reconciliation is transferred to **v0.0.2** and physical behavior to **v0.1.0**. |
| Two- and three-segment golden compiler examples; deterministic output, checkpoints and source preservation | Met for the restricted synthetic legacy composer. The comments are inert and cannot gate a printer. Their source-to-source assertions do not prove the real job safe. |
| Real slicer analysis and combined artifact | Met under the amendment: deterministic non-executable IR for both supplied OrcaSlicer files, with original lines, candidate boundaries, conditional contracts and symbolic checkpoints. Boundaries are not reviewed, and retained ranges are not validated as an executable continuous print. |
| Versioned manifest, schema and validation report | Met for the v3 documented manifest contract: the built-in validator checks required structure, hashes and derived content, reanalyzes original sources and verifies blockers. It is not a general JSON Schema engine, signature or authenticity check. Files are atomic individually; the three-file set is not transactional. |
| Target firmware behavior and diagnostics | Met for conditional analysis of the confirmed reference: G17 warning and the 20 evidenced non-depositing Spiral Z-hop arcs are retained, and unsupported P contexts and depositing arcs remain blocking. Binary source identity and other capabilities remain unverified. |
| OctoPrint 1.11.x / 2.0.x | Discovery smoke tests passed on 1.11.2/Python 3.10.18 and 2.0.1/Python 3.14.10, without printers. Other combinations and runtime APIs are unverified; Python 3.7/3.8 are unsupported. |
| Thumbnail descriptors and diagnostics | The inspected fixtures have bounded thumbnail descriptors and line-located diagnostics. No thumbnail decoding, UI preview, exhaustive dialect support or full independent diagnostics after unknown state is claimed. |
| All original source bytes unchanged | Met for both supplied files by before/after hashes and real-source tests. Full source files remain external and are required to revalidate. |

## Explicitly transferred requirements

These are preserved requirements, not incomplete backbone features or permission to execute:

| Destination | Transferred requirements |
| --- | --- |
| **v0.0.2 runtime and checkpoint engine** | Executable state reconciliation; printer command queue synchronization; checkpoint gating; pause and resume; manual transport confirmation; host warning handling; runtime enforcement of execution blockers; simulated printer execution. |
| **v0.0.3 alignment and transition geometry** | Per-transition fabric displacement; entry and exit anchors; seam geometry; parking coordinates; obstacle envelopes; transition trajectory generation; clearance validation. |
| **v0.1.0 physical MVP validation** | Physical printer testing; actual extrusion and retraction; fabric and magnet insertion; end-to-end collision clearance; continuous printing over fabric; final live execution eligibility. |

The future UI, progress, optional LCD bridge, localization, runtime journal and integrations remain in their original roadmap milestones. Richer general-purpose slicer coverage, thumbnail decoding, broad fuzzing, full Python/OctoPrint version matrices and a general JSON Schema engine are not represented as completed or as verified by this closure. No physical clearance, firmware identity, source authenticity, continuous execution or actual extrusion equivalence is claimed.

The broader §8 manifest vision also describes estimated durations, operator instruction text, full thermal/parking policy, seam metadata and thumbnail references; the current conditional manifest does not supply all of those fields. They remain open product requirements, with geometry and runtime-dependent fields governed by the transfers above; this closure does not claim those fields exist. The current manifest is the narrower approved offline artifact and deliberately keeps unknown values unresolved.

## v0.0.2 simulation progress

We have implemented a simulation-only coordinator, checkpoint gate, manual transport abstraction, versioned events and journal, thermal/position model, and bounded fake queues. Synthetic two- and three-segment cycles and adversarial cases are tested. No OctoPrint communication hook or live adapter is registered. The [runtime review](v0.0.2-runtime.md) records remaining work: in particular, proof of queue gating against actual OctoPrint interfaces is not complete. Restricted restoration commands are now planned and validated in the fake host; they are not sent to a real host. We have not marked v0.0.2 complete or relaxed any physical execution blocker.


## v0.0.2b review

We plan and verify restricted restoration commands using the existing modal tracker, keep the fake printing gate sealed through restoration, and require a separate correlated fake barrier before resuming. We exercised a conventional job against the bundled virtual printer on OctoPrint 1.11.2 and 2.0.1 with the plugin loaded. The [review](v0.0.2b-review.md) distinguishes that evidence from a host queue-gating proof. The host adapter remains disabled and v0.0.2 remains open; no physical blockers have been removed.

## v0.0.2c host gating spike

We compared consolidated directives, bounded admission, and a test-only hybrid hook on OctoPrint 1.11.2 and 2.0.1 using virtual printers. We observed competing API/plugin commands, pause/resume scripts, a delayed barrier, resend with a replayed marker and missing resend tags, an emergency force-send path, cancellation and virtual reconnection. The [spike report](v0.0.2c-host-spike.md) and [proposed ADR](adr/0002-host-admission-and-barriers.md) distinguish these observations from guarantees. Controlled admission remains the recommended starting point, but host-wide ownership and replay-safe barrier correlation are not proven. The real adapter remains disabled and v0.0.2 stays open.


## v0.0.2d identifiable barriers and ownership

Controlled block admission is selected, subject to separate admission, ownership and correlation gates. We inspected M400/M118 in the reference firmware and tested session-bound nonce identities, forged and duplicate messages, numbered resends, cancellation and generation invalidation on both virtual OctoPrint versions. Exact matching messages did not establish ownership; the test guard kept them non-authorizing. The [review](v0.0.2d-barriers-and-ownership.md) distinguishes reference source, synthetic policy and virtual-host evidence. No supported prevention of all unsafe external commands was established, no host adapter was enabled, and v0.0.2 remains open.

## Unified workflow decision

| Requirement | Current status |
| --- | --- |
| Simulation-focused runtime | Complete as isolated simulation research; not a production printing backend. |
| Unified printable G-code and state reconciliation | Open. The inert preview preserves selected source bodies but does not establish continuity or emit printable output. |
| Native pauses | Three `@pause` directives and host continuation passed in synthetic, non-motion virtual jobs on OctoPrint 1.11.2 and 2.0.1. Real bodies, pause scripts and LCD remain unverified. |
| Alignment marks, per-transition geometry and parking | Open; the preview identifies required inputs without inventing physical values. |
| Exclusive ownership, authenticated barriers and custom host adapter | Removed from MVP acceptance; earlier experiments are historical research. |
| Physical printing and obstacle clearance | Blocked until reviewed and independently validated. |

## v0.0.3 progress

The synthetic compiler and conditional layout are described in the [progress report](v0.0.3-progress.md). A complete synthetic file passed three virtual pause/resume cycles on both OctoPrint versions using empty scripts and compiler-owned parking. The script-owned synthetic workflow also passed on both versions with XYZ, logical E, feed and mode checks. Real scripts and source-state continuity, physical alignment and clearance remain open. The synthetic output is not a real printable candidate.

## v0.0.3b real-source candidate

The [candidate review](v0.0.3b-real-candidate.md) records the virtual-only real-source compilation, retained source commands, modeled extrusion reconciliation, provisional alignment marks and three-stage layout. Both supported OctoPrint versions exercised the complete candidate on accelerated virtual printers. Physical execution and clearance remain unapproved.

## v0.0.3c refinement

The [refinement review](v0.0.3c-review.md) covers elevated marker travel, source-state restoration, accumulated header metadata, elevated entry travel and a conservative shutdown-path review. The revised candidate remains physically unapproved. Pause-position and insufficient-clearance cancellation are not established by template rendering, and the scripts remain disabled.

## v0.0.3 dry-run preparation

The [dry-run review](v0.0.3-dry-run-review.md) records the elevated finalization, motion-only candidate and controlled virtual tests. Physical execution and the actual installed scripts remain unapproved.
