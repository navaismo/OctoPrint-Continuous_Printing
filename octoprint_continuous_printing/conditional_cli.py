"""Create non-executable conditional job IR; never create printer G-code."""
import argparse
import json
from pathlib import Path
from .__main__ import write_atomic
from .core.conditional import build_job
from .core.parser import ValidationError


def main():
    parser = argparse.ArgumentParser(description='Build non-executable conditional job IR; no printer communication.')
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--machine-profile', type=Path)
    parser.add_argument('sources', nargs='+', type=Path)
    args = parser.parse_args()
    try:
        outputs = [args.output_dir / n for n in ('continuous-job.ir.json', 'manifest.json', 'validation.json')]
        protected = {p.resolve() for p in args.sources}
        if args.machine_profile:
            protected.add(args.machine_profile.resolve())
        if any(p.resolve() in protected or p.is_symlink() for p in outputs):
            raise ValidationError('output would overwrite a source or symbolic link')
        profile = json.loads(args.machine_profile.read_text(encoding='utf-8')) if args.machine_profile else None
        ir, manifest, report = build_job(args.sources, machine_profile=profile)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        for path, data in zip(outputs, (ir, manifest, report)):
            write_atomic(path, data)
    except (ValidationError, OSError, ValueError, TypeError) as exc:
        parser.exit(1, 'Conditional IR failed: %s\n' % exc)
    print('Non-executable conditional IR written to %s. NOT APPROVED FOR LIVE PRINTING.' % args.output_dir)


if __name__ == '__main__':
    main()
