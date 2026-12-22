# ADR 0001: Conditional non-executable continuous job IR

Status: **accepted**, 2026-11-25, by project decision; incorporated in TDD §16. Scope: v0.0.1 offline only.

## Context

The two OrcaSlicer files have independently recognizable bodies, but their start G-code moves before establishing coordinate and extrusion modes. At the original proposal, firmware capabilities and coordinate bounds were unconfirmed; mesh, physical retraction state and inter-segment transition geometry remain unestablished. The existing compile-only G-code composer requires compatible simulated boundary states; using it here would require unsupported defaults or invented movement. The original TDD §6.1/§7.1 and §13 require validation and compilation with stricter boundary, advance and geometry assumptions. It also makes clear that v0.0.1 must not provide live printing.

## Approved clarification

Milestone v0.0.1 establishes a deterministic offline compilation and analysis foundation. A combined **non-executable** job representation may contain explicitly unresolved physical transitions and firmware requirements. Executable G-code generation and end-to-end machine-state reconciliation require subsequent milestones and appropriate verification. The approved amendment transfers executable-state and physical requirements to the milestones listed in the [compliance matrix](../compliance.md); it does not waive their safety gates. It does not authorize changing firmware, making physical movements, streaming, or enabling printing.

## Decision and scope

The authoritative artifact is JSON IR version 1, not a printable G-code program. It includes every original source line with source position, candidate ranges, independently analyzed contracts, ordered symbolic checkpoints and a symbolic transition. Intermediate startup/shutdown lines are preserved as reference; sequence selection is provisional and does not establish that omission is safe. No executable transition is generated. Unknown values remain null with `UNKNOWN` status; values established by source commands carry source lines and are conditional on the source running under the stated firmware assumptions. `physically_verified` is false throughout. Entry/exit contracts represent source-derived requirements, not verified continuity. In particular, extrusion pressure and physical retraction remain unknown.

Validation dimensions are independent: source identity and supported command shapes can pass while firmware compatibility, machine bounds, state reconciliation, clearance and physical safety remain unresolved; live execution is blocked. Source SHA-256 values bind the exact bytes, while IR records preserve each decoded line without its newline representation. The manifest binds IR and report hashes and checks every source record and the derived analysis again. Hash integrity is not a signature and does not establish source authenticity or physical safety.

The separate manifest schema version 3 denotes the conditional IR format; the older version 2 G-code manifest remains distinct. The schema is descriptive; the built-in `validate_ir_manifest` enforces the documented required fields, hashes, source records, derived segment analysis, sequence, capability requirements and blocking status. It is not a general JSON Schema engine. Output files are individually atomic, not a transactional set. No preview is emitted, avoiding any confusion with executable G-code.

For the supplied files, the confirmed reference and source-specific assessments below supersede the original uncertainty for `G17` and `G3 P1`; other installed-firmware behavior remains unverified. The IR separately records that a reference firmware configuration enables ARC_SUPPORT while disabling CNC_WORKSPACE_PLANES and ARC_P_CIRCLES; that reference configuration is not proof of the installed build. Arc extents are conditional on the indicated plane and body entry state; the full-circle XY extrema do not prove target bounds or physical safety. Layer markers and finalization boundaries are candidates and require human review.

## Consequences

The deliverable supports review of ordered source ranges, source-derived entry/exit state and unresolved transition requirements. It does not establish that the source startup is valid from an arbitrary prior state, that retained physical extrusion is equivalent after a manual transition, that a valid mesh exists, or that tools/fabric/fixtures are collision-free. The old synthetic G-code acceptance and source-based equivalence criteria remain separate from this new conditional representation. We approved the amendment; v0.0.2 is not started by this decision.

## Confirmed firmware reference update

We identified the target firmware build and confirmed ARC_SUPPORT enabled, with CNC_WORKSPACE_PLANES and ARC_P_CIRCLES disabled. The private reference profile preserves the reported M115 and M211 evidence and records that the reference commit is newer than the installed binary build. The initial diagnostic IR recorded G17 and G3 P1 as a firmware-compatibility failure; the later source-context review below supersedes that classification for the matched travel helices. Earlier statements above describing all three capabilities as unverified are superseded only for this confirmed reference; exact binary revision, other capabilities, transition geometry and physical safety remain unresolved. See the private assessment for details.

## Spiral Z-hop policy clarification

We confirmed Spiral Z-hop is intentional, and both actual files contain corroborating slicer settings and a retract → G17 → no-E rising G3 P1 → XY travel → descend → unretract pattern. The target reference still executes the arc, ignoring P; G17 emits an unknown-command warning. The IR therefore preserves both commands, classifies matched arcs as non-depositing travel with an ignored-parameter warning, and records G17 as a warning. It retains the P-enabled two-turn interpretation as an alternate, does not assert exact source turn-count intent, and does not apply a rewrite. Cases without this evidence remain blocking. Physical clearance, source-to-source state reconciliation and live execution remain blocked.
