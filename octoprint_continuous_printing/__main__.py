"""Offline compiler. Never registers or sends a job to OctoPrint."""
import argparse
import json
import os
from pathlib import Path
import tempfile
from .core.compiler import compile_job
from .core.models import MachineProfile, Segment
from .core.parser import ValidationError
from .core.validator import DiagnosticsError


def write_atomic(path, data):
    fd, name = tempfile.mkstemp(prefix='.ocp-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description='Compile-only G-code analysis; never print the output.')
    parser.add_argument('plan', type=Path)
    parser.add_argument('output_dir', type=Path)
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text(encoding='utf-8'))
        profile = MachineProfile(**plan['profile'])
        segments = [Segment(**dict(s, path=str(args.plan.parent / s['path']))) for s in plan['segments']]
        dest = args.output_dir
        outputs = [dest / 'COMPILE-ONLY-NOT-FOR-PRINTING.gcode.txt', dest / 'manifest.json', dest / 'validation.json']
        protected = {Path(s.path).resolve() for s in segments} | {args.plan.resolve()}
        if any(p.resolve() in protected or p.is_symlink() for p in outputs):
            raise ValidationError('output would overwrite an input or symlink')
        artifact, manifest, report = compile_job(profile, segments)
        dest.mkdir(parents=True, exist_ok=True)
        for path, data in zip(outputs, (artifact, (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode(),
                                         (json.dumps(report, indent=2, sort_keys=True) + '\n').encode())):
            write_atomic(path, data)
    except DiagnosticsError as exc:
        parser.exit(1, json.dumps(exc.report(), indent=2, sort_keys=True) + '\n')
    except (ValidationError, ValueError, TypeError, KeyError, OSError) as exc:
        parser.exit(1, 'Compilation failed: %s\n' % exc)
    print('Compile-only artifacts written to %s; NOT APPROVED FOR LIVE PRINTING.' % dest)


if __name__ == '__main__':
    main()
