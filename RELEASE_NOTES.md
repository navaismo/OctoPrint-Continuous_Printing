# OctoPrint Continuous Printing v0.1.0-alpha2

We have demonstrated a segmented PETG print on continuous fabric, manually repositioned between segments on a conventional printer. This experimental release candidate packages the existing workflow, optional LCD integration, update checking, documentation, photographs and magnetic grip design.

Install the wheel or source ZIP with OctoPrint Plugin Manager and restart. Existing Continuous Printing settings and OctoPrint pause/resume scripts are not intentionally replaced. Review those scripts and the machine's actual travel and clearances before use; motion-only runs need non-extruding scripts.

The assembly editor is a visual reference and does not transform the source toolpaths. Physical results are specific to the tested setup, LCD ETA is an estimate, and not all G-code dialects or printers are supported. See [README](README.md), [compatibility](docs/compatibility.md) and the [physical milestone](docs/milestones/v0.1.0-alpha.md).
