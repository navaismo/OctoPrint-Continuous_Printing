"""Versioned, atomically replaced simulation journal."""
import json
import os
import tempfile
from pathlib import Path


class Journal:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        data = json.loads(self.path.read_text(encoding='utf-8'))
        if data.get('schema_version') != 1 or not isinstance(data.get('events'), list):
            raise ValueError('invalid journal')
        if [event.get('sequence') for event in data['events']] != list(range(1, len(data['events']) + 1)):
            raise ValueError('invalid event sequence')
        return data

    def write(self, state, events):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps({'schema_version': 1, 'state': state, 'events': events}, sort_keys=True, separators=(',', ':')) + '\n'
        fd, name = tempfile.mkstemp(prefix='.ocp-journal-', dir=str(self.path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def mark_recovery_required(self):
        """Record a restart without reconstructing a live session or resuming it."""
        data = self.read()
        state = data.get('state')
        if not isinstance(state, dict) or state.get('lifecycle') in ('COMPLETE', 'CANCELLED', 'FAULT', 'RECOVERY_REQUIRED'):
            raise ValueError('journal does not describe an interrupted active job')
        state = dict(state, lifecycle='RECOVERY_REQUIRED', position_confident=False, expected_action='manual_recovery')
        events = list(data['events'])
        previous = events[-1] if events else {}
        events.append(dict(previous, **state, schema_version=1, sequence=len(events) + 1, type='recovery_required'))
        self.write(state, events)
        return state
