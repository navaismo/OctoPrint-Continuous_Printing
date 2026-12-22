# OctoPrint compatibility matrix

**v0.1.0-alpha:** The reported physical proof of concept used OctoPrint 2.0.2 with Continuous Printing v0.0.6.dev6 and the existing LCD_E3V3SE plugin. The records below describe earlier automated checks, not a fresh alpha compatibility certification. The plugin requires Python 3.9 or later. The physical result is limited to the tested machine and setup; see the [milestone](milestones/v0.1.0-alpha.md).

## Historical checks

| Target | Python | Actual evidence | Limits |
| --- | --- | --- | --- |
| 1.11.2 | 3.10.18 | Wheel installed into disposable cached official OctoPrint image; `pip check` passed; plugin manager discovered and enabled Continuous Printing 0.0.1; application reached localhost listening state without plugin initialization errors | Container had no network. Built-in health checks logged failures fetching freshness/EOL data; startup was therefore not entirely error-free. No printer connected. Other 1.11 releases and Python versions untested. |
| 2.0.1 | 3.14.10 | Isolated venv installed official OctoPrint and the wheel; plugin manager found it enabled; fresh non-safe-mode server reached localhost listening state; reusable smoke test passed | No printer connected. Other 2.0 releases and Python versions untested. |
| 1.11.x on Python 3.7 or 3.8 | 3.7/3.8 | [OctoPrint release notes](https://github.com/OctoPrint/OctoPrint/releases) state 1.11 supports those versions | This package requires Python 3.9+, so it cannot install there. |
| Earlier 1.x, including 1.1.18 | varies | OctoPrint gained Python 3 support in 1.4 ([migration guide](https://docs.octoprint.org/en/main/plugins/python3_migration.html)) | 1.1.18 is unsupported; other earlier releases untested. |
| Core with no OctoPrint | 3.14.10 | 13 unit tests and CLI executed using system environment | Other versions in CI matrix are configured, not yet observed passing. |

Both tested combinations use the same wheel/codebase. The entry point has no live mixins or startup hooks, so initialization here means successful OctoPrint plugin discovery and module loading, not testing a future runtime implementation. CI defines separate core and OctoPrint smoke matrices; its results are not represented as local test results. Version 2.0 removed older deprecated APIs; no application APIs are used by this offline milestone ([migration guide](https://docs.octoprint.org/en/main/plugins/migration_2_0_0.html)). Python 3.9 minimum is a deliberate scope restriction, not a claim that all OctoPrint 1.11 installations meet it.

## v0.0.1c regression

The 1.11.2/Python 3.10 and 2.0.1/Python 3.14 combinations remain the specified regression targets. See the latest run results in the local real-source assessment; no statement about firmware arc capability follows from OctoPrint discovery.

On the v0.0.1c build, the package was rebuilt and reinstalled. The reproducible smoke test again discovered the plugin enabled and reached the listening state on OctoPrint 1.11.2 / Python 3.10.18 (network-isolated cached image, `pip check` passed) and OctoPrint 2.0.1 / Python 3.14.10 (isolated venv). Both tests disabled automatic printer connection. This verifies installation/discovery for those combinations only.

## Conditional IR regression

For the conditional-IR implementation, a freshly built wheel was installed into the isolated 2.0.1/Python 3.14.10 venv and the cached, network-isolated 1.11.2/Python 3.10.18 container. The plugin was discovered and enabled and OctoPrint reached localhost listening state in both. `pip check` passed in the 1.11 container. Neither smoke test connected a printer or exercised runtime checkpoint behavior.

## Spiral Z-hop acceptance review

The OctoPrint smoke suite was repeated after the spiral Z-hop compatibility update: the plugin was discovered and OctoPrint reached the listening state on 1.11.2 / Python 3.10.18 (network-isolated cached container; `pip check` passed) and 2.0.1 / Python 3.14.10 (isolated venv). Printer autoconnection was disabled. These checks do not test live streaming, host handling of G17 warnings, or physical printing.
