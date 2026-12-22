# v0.0.1 backbone closure — 2026-11-25

**Complete under the approved amended offline acceptance criteria.** The authoritative artifact is structured non-executable IR. Feature development on the backbone is frozen. The separate [v0.0.2 plan](v0.0.2-implementation-plan.md) is prepared for review only; no runtime implementation is authorized by closure.

We approved the [TDD amendment](OctoPrint_Continuous_Printing_TDD.md) and the [architecture decision](adr/0001-conditional-job-ir.md). The [compliance matrix](compliance.md) records the explicit v0.0.2, v0.0.3 and v0.1.0 transfers and implementation limits. The existing two-segment golden and added three-segment golden cover the restricted synthetic composer; real-source acceptance is the conditional IR, not executable G-code.

## Verification

- `python3 -m unittest discover -s tests -v`: 35 tests passed, including real-source analysis, deterministic builds, source preservation, synthetic golden cases, firmware-context exceptions and integrity tampering.
- With the confirmed profile and both original source files, two independent in-memory builds produced identical bytes. They matched all three saved artifacts byte for byte, and `validate_ir_manifest` passed after reanalysis of the original inputs. The report remains `CONDITIONAL`, `live_print_approved: false`, with eight execution blockers.
- The validator now rejects unsupported IR/report versions, an executable report, forged analysis dimensions, missing source adapter metadata and missing or duplicate blockers, including when artifact hashes are recomputed. Hashes are consistency checks, not signatures.
- Plugin discovery and listening-state smoke tests on OctoPrint 1.11.2/Python 3.10.18 and 2.0.1/Python 3.14.10 were completed in the preceding acceptance review with printer autoconnection disabled; see [compatibility](compatibility.md). They predate the final validator-only hardening and do not exercise runtime or physical hardware.

The two original sources remain outside the repository and are needed for future revalidation. The IR maintains original commands and records G17 warnings and target-reference semantics for the 20 evidenced non-depositing Spiral Z-hop arcs. Other P contexts and extruding arcs retain blocking diagnostics. Boundary review, installed binary identity, state reconciliation, physical geometry, obstacle clearance and runtime gating remain unresolved. A successful offline analysis does not establish physical execution eligibility.
