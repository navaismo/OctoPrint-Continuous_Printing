# Representative validation reports

A successful synthetic job includes a warning rather than any live-print approval:

```json
{"schema_version": 1, "result": "pass_compile_only", "live_print_approved": false,
 "findings": [{"severity": "warning", "code": "LIVE_PRINT_PROHIBITED", "source": null,
 "line": null, "segment": null, "suggestion": null,
 "message": "No runtime gating, parking, collision or physical safety validation is implemented."}]}
```

A source with two unsupported commands can produce independently located blocking findings:

```json
{"schema_version": 1, "result": "failed", "live_print_approved": false,
 "findings": [
   {"severity": "error", "code": "UNSUPPORTED_COMMAND", "source": "bad.gcode", "line": 2,
    "segment": "s1", "message": "unsupported command or parameters: G4",
    "suggestion": "Use a supported command or exclude the source."},
   {"severity": "error", "code": "UNSUPPORTED_COMMAND", "source": "bad.gcode", "line": 5,
    "segment": "s1", "message": "unsupported command or parameters: G5",
    "suggestion": "Use a supported command or exclude the source."}
 ]}
```

The compiler continues lexical/allowlist checks after an error but stops state simulation for that source at its first state-affecting failure. Other sources are checked independently. Some plan or cross-source failures still use a general `COMPILE_BLOCKED` finding without a precise source line, and not all independent state errors are aggregated. These are diagnostic limitations, not permission to continue with uncertain state.
