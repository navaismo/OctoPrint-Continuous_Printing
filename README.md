# OctoPrint Continuous Printing

<img src="docs/images/continuous-printing-logo.svg" alt="Continuous Printing logo" width="120">

![Release: v0.1.0-alpha2](https://img.shields.io/badge/release-v0.1.0--alpha2-8552c4)
[![License: MIT](https://img.shields.io/badge/license-MIT-8552c4)](LICENSE)
[![OctoPrint: 1.11.x and 2.0.x](https://img.shields.io/badge/OctoPrint-1.11.x%20%7C%202.0.x-8552c4)](docs/compatibility.md)
![Python: 3.9+](https://img.shields.io/badge/Python-3.9%2B-8552c4)

**Print beyond your build plate.**

We combine independently sliced G-code segments into one OctoPrint job so we can print larger segmented designs on a continuous fabric substrate with a conventional 3D printer.

<img src="docs/images/proof-of-concept/20261222_140917.webp" alt="A segmented PETG design printed on fabric, extending beyond the printer's build plate" width="30%">

In our first physical proof of concept, we printed PETG segments onto fabric, repositioning it by hand between segments. This is continuous **substrate** printing, not continuous extrusion: the printer pauses and the fabric moves; the build plate itself is not infinite. See the [physical milestone](docs/milestones/v0.1.0-alpha.md) for photos and details.

## What it does

- Combines multiple G-code files into one job, keeping the first startup, segment print bodies and final shutdown.
- Uses native OctoPrint pauses for fabric insertion and manual repositioning.
- Shows an assembly preview, segment thumbnails and print information. The preview is a visual guide; moving or rotating a preview does **not** change source toolpaths.
- Generates a separate motion-only dry run, with no heating or extrusion in its G-code.
- Updates global layers and progress and works with the existing optional LCD_E3V3SE plugin, without a firmware or LCD plugin patch.

## Interface

We arrange the print sequence, preview the assembly and generate the job in one tab. These screenshots show the current interface with example data.

<img src="docs/images/screenshots/continuous-printing-workflow.webp" alt="Continuous Printing workflow with two example segments, an assembly preview and G-code generation controls" width="75%">

The assembly reference helps us plan manual fabric alignment; the visual placement does not change the printed toolpaths.

<img src="docs/images/screenshots/assembly-reference.webp" alt="Assembly reference showing two example segment contours" width="75%">

## Install

Use **Settings → Plugin Manager → Get More → … from an uploaded archive** to install the supplied wheel or source ZIP, then restart OctoPrint. We support OctoPrint 1.11.x and 2.0.x with Python 3.9 or newer. The physical proof of concept used OctoPrint 2.0.2; see [compatibility](docs/compatibility.md) for the scope of other checks.

Once releases are available on GitHub, OctoPrint's Software Update plugin checks for newer versions, including prereleases. Updates are installed only when requested in OctoPrint.

## Configure

Select an accurate active printer profile. Under **Settings → Continuous Printing**, check the printer travel bounds, parking position and lift against your machine. Nominal profile dimensions do not establish the actual software endstops or clearance.

Review the existing OctoPrint pause and resume scripts for your setup. We provide disabled script drafts as a starting point and never replace existing scripts automatically. A dry run needs non-extruding pause **and** resume scripts; global scripts can otherwise extrude even if the generated file does not.

## Prepare and print

1. Slice each segment separately for the same printer, material and compatible print settings. Keep the intended segment order and original placement in mind; the plugin preserves the source toolpaths.
2. In the **Continuous Printing** tab, upload or select at least two G-code files and arrange them in order. Use the assembly preview to plan the layout.
3. Check the printer and script settings, choose an output name, and generate G-code or a dry run. The file is saved in OctoPrint; nothing starts automatically.
4. Start with a clear plate. The first layer is printed as a reference. At the pause, place and tension the fabric, then position the magnetic grips clear of the nozzle and toolhead paths.
5. At each repositioning pause, remove the assembly and fixtures, clear and replace the plate if needed, and allow it to stabilize. The next first layer provides a reference for manually aligning the fabric before continuing.

The [magnetic grip guide](docs/magnetic-grips.md) includes the Type B design used in the proof of concept. Check the full path and clearance of the nozzle, toolhead, probes, fabric and fixtures for each setup; the demonstrated Z clearance is not a universal safe value.

## Alpha status and limitations

This is an experimental alpha, demonstrated on one physical configuration. G-code dialect support is limited to the commands the compiler understands, and a visual preview does not guarantee collision clearance. Source time and LCD ETA are estimates and do not guarantee completion time. Optional LCD features depend on the installed LCD_E3V3SE and firmware. Try a motion-only dry run with compatible scripts before printing a new setup.

## License and credits

Created and maintained by [navaismo](https://github.com/navaismo). The code and included grip designs are available under the [MIT License](LICENSE). Thanks to the OctoPrint, Marlin and LCD_E3V3SE communities and everyone contributing to the project.
