# ADR 0002: Ordinary OctoPrint jobs and native pauses

**Status: accepted.** This decision supersedes the earlier controlled-admission and host-ownership direction.

## Decision

We are building a compiler and workflow assistant. It will produce one ordinary G-code file, with one startup and one shutdown, ordered segment bodies and native pauses for fabric handling. OctoPrint and Marlin retain their normal job, queue, serial, pause, resume, cancel and emergency behavior. We will not build a replacement streaming engine, exclusive session protocol, authenticated barrier, custom serial adapter or firmware-assisted protocol for the MVP.

We use conventional supervised printing assumptions, including no conflicting manual movement during material intervention. Those assumptions are not exclusive access or safety-rated isolation. Source integrity, firmware compatibility, reviewed physical geometry and explicit continuation remain required.

## Workflow and open work

The proposed sequence prints alignment marks, the first base layer and an insertion pause; every intermediate transition then presents a repositioning pause before the next base layer, followed by another insertion pause. We do not add a repositioning pause after the final segment. We must avoid duplicated host-script and compiler-generated parking or restoration, and must validate state reconciliation and transition geometry before producing a printable job.

The current preview is deliberately inert. It includes source bodies and proposed pause locations but does not generate physical marks, parking, transition motion or executable state restoration. Its report records these blockers. A synthetic, non-motion ordinary job exercised the OctoPrint `@pause` directive and host continuation three times on OctoPrint 1.11.2 and 2.0.1 with the bundled virtual printer; it did not verify physical motion, LCD continuation or configured pause scripts.

The earlier [host gating](../v0.0.2c-host-spike.md) and [barrier](../v0.0.2d-barriers-and-ownership.md) experiments remain available as historical research. Their ownership and correlation gates are not MVP acceptance criteria. The fake runtime remains isolated research and is not an OctoPrint printing backend.
