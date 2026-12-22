"""Independent diagnostics; simulation stops after a source loses trusted state."""
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Optional
from .modal_state import ALLOWED, State, apply
from .parser import ValidationError, parse


@dataclass(frozen=True)
class Diagnostic:
    severity: str
    code: str
    source: Optional[str]
    line: Optional[int]
    segment: Optional[str]
    message: str
    suggestion: Optional[str] = None
    command: Optional[str] = None
    machine_state: Optional[dict] = None
    constraint: Optional[str] = None


class DiagnosticsError(ValidationError):
    def __init__(self, diagnostics):
        self.diagnostics = diagnostics
        super().__init__('; '.join(d.message for d in diagnostics))

    def report(self):
        return {'schema_version': 1, 'result': 'failed', 'live_print_approved': False,
                'findings': [asdict(d) for d in self.diagnostics]}


def preflight(profile, segments, max_bytes):
    findings = []
    for i, seg in enumerate(segments):
        source, identifier = Path(seg.path).name, 's%d' % (i + 1)
        def add(code, line, message, suggestion=None, command=None, state=None):
            findings.append(Diagnostic('error', code, source, line, identifier, message, suggestion,
                                       command, asdict(state) if state is not None else None, code))
        try:
            with open(seg.path, 'rb') as f:
                data = f.read(max_bytes + 1)
            if len(data) > max_bytes:
                add('SOURCE_TOO_LARGE', None, 'source exceeds size limit')
                continue
            text = data.decode('utf-8')
        except (OSError, UnicodeError) as exc:
            add('SOURCE_UNREADABLE', None, str(exc))
            continue
        rows = text.splitlines()
        if not 0 < seg.startup_end < seg.body_end < len(rows):
            add('INVALID_REGIONS', None, 'invalid or empty source regions', 'Review startup and body end lines.')
            continue
        state = State()
        trusted = True
        for n, raw in enumerate(rows, 1):
            try:
                line = replace(parse(raw)[0], number=n)
            except (ValidationError, IndexError) as exc:
                # An empty line is valid, unlike a string with zero splitlines.
                if not raw:
                    continue
                add('INVALID_SYNTAX', n, str(exc).replace('line 1:', 'line %d:' % n), 'Correct the source syntax.')
                trusted = False
                continue
            if line.command and (line.command not in ALLOWED or set(line.params) - set(ALLOWED[line.command])):
                add('UNSUPPORTED_COMMAND', n, 'unsupported command or parameters: %s' % line.command,
                    'Use a supported command or exclude the source.', line.command, state if trusted else None)
                trusted = False
                continue
            if trusted:
                region = 'startup' if n <= seg.startup_end else 'body' if n <= seg.body_end else 'shutdown'
                try:
                    apply(state, line, profile, region)
                except ValidationError as exc:
                    add('STATE_OR_POLICY', n, str(exc), 'Review the command and machine profile.', line.command, state.copy())
                    trusted = False
    return findings
