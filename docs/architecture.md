# Architecture decisions

The alpha combines the compiler, OctoPrint interface and native pause/resume workflow. The core remains usable without OctoPrint; optional LCD updates use the existing LCD_E3V3SE integration. Code and designs use the MIT license. See [the TDD](OctoPrint_Continuous_Printing_TDD.md), [compatibility](compatibility.md), and [compliance](compliance.md). The dated decisions below describe earlier milestones and do not override the current workflow.

## Decisions

- Use a single Marlin-oriented subset, and fail closed on unmodeled commands. XYZ and E modes, logical E reset, feed, heater/fan targets and selected acceleration settings are tracked. The [command specification](gcode-spec.md) describes assumptions and unsupported cases.
- Require reviewed source ranges. Startup sequences must match; source-vs-compiled extrusion is compared per move, rather than inserting E resets or guessing restoration. The final shutdown is also simulated against the selected independent source. No physical reset, priming or retraction is inserted.
- Use an adapter interface with normalized metadata. Orca support is restricted to evidence in the actual 2.3.1 files and requires explicit end-of-body review; see [slicer notes](slicers.md).
- Gather syntactic and allowlist errors independently, but stop simulating a source once state is uncertain. The output is never offered as live-printable. Static bounds do not establish physical clearance. Compilation returns an inert-marker text artifact and a versioned manifest; writes are atomic individually, not as a set.
- CI defines Python and real OctoPrint smoke tests. Actual results and network-related issues are recorded separately rather than inferred from the workflow file.

v0.0.1 backbone feature development is frozen following the amended offline acceptance review. Do not start 0.0.2 runtime implementation without explicit authorization. Future host queue gating requires a separate public-API and delayed-ack/resend/cancellation proof; no present marker or M400 guarantees it.

## v0.0.1c — real-source findings

Our private real-source assessment records source counts, firmware evidence, unverified boundary candidates, geometric anchors and the explicit discrepancy between unresolved offline transitions and the original TDD live-preflight gate. G2/G3 center-offset XY bounds are analyzed as circular sweeps, with configurable firmware capability checks. A symbolic transition policy records unresolved items without generating a movement. This is not a fully implemented transition compiler, and the supplied real files cannot yet be compiled into executable G-code; their non-executable IR is available. The manifest is now schema version 2 because these required fields are incompatible with earlier version 1 manifests; version 1 is rejected rather than guessed. It includes profile, layer and symbolic transition fields; [the schema](schema/job-manifest-v2.schema.json) is descriptive, while `validate_manifest` checks required fields, ordered references and hashes without an external JSON-schema library. It does not yet prove full JSON Schema conformance or source-map completeness.

## Conditional job representation

[ADR 0001](adr/0001-conditional-job-ir.md) records the approved TDD amendment for a deterministic non-executable JSON IR with explicit unresolved contracts and transitions. Safety preflight requirements remain in force at their assigned future gates. We keep real-file IR, manifests and validation reports private; the separate manifest version 3 is documented in [its schema](schema/conditional-ir-manifest-v3.schema.json). The earlier version 2 G-code manifest remains unchanged as a separate format.
