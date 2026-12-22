"""Version 2 manifest validation and explicit content-integrity verification."""
import hashlib
import math
import re
from pathlib import Path
from .parser import ValidationError

HEX = re.compile(r'^[0-9a-f]{64}$')


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def validate_manifest(manifest, artifact, source_paths):
    """Validate required fields and hashes against caller-supplied trusted file paths.

    Source basenames are descriptive; callers supply a mapping from segment ID to
    a controlled path. This function never resolves paths from manifest content.
    """
    def require(condition, message):
        if not condition:
            raise ValidationError('manifest: ' + message)

    require(isinstance(manifest, dict) and manifest.get('schema_version') == 2, 'unsupported schema')
    require(manifest.get('mode') == 'compile_only' and manifest.get('live_print_approved') is False, 'invalid approval state')
    require(isinstance(manifest.get('compiler_version'), str) and manifest['compiler_version'], 'missing compiler version')
    require(manifest.get('validation_status') == 'pass_compile_only', 'invalid validation status')
    require(isinstance(manifest.get('profile'), dict) and isinstance(manifest.get('firmware_profile'), str), 'missing machine or firmware profile')
    require(manifest['profile'].get('firmware_id') == manifest['firmware_profile'], 'firmware profile mismatch')
    require(isinstance(manifest.get('source_map'), list) and isinstance(manifest.get('omitted_lines'), list), 'missing source mapping')
    import json
    profile_hash = _hash(json.dumps(manifest['profile'], sort_keys=True, separators=(',', ':')).encode())
    require(manifest.get('profile_sha256') == profile_hash, 'machine profile hash mismatch')
    compiled = manifest.get('compiled')
    require(isinstance(compiled, dict) and isinstance(compiled.get('sha256'), str) and HEX.fullmatch(compiled['sha256']), 'missing artifact hash')
    require(isinstance(artifact, bytes) and _hash(artifact) == compiled['sha256'], 'artifact hash mismatch')
    segments = manifest.get('segments')
    require(isinstance(segments, list) and 2 <= len(segments) <= 16, 'invalid segments')
    ids = []
    for index, seg in enumerate(segments, 1):
        require(isinstance(seg, dict), 'invalid segment')
        sid = seg.get('id')
        require(sid == 's%d' % index, 'inconsistent segment order or ID')
        ids.append(sid)
        require(isinstance(seg.get('source'), str) and Path(seg['source']).name == seg['source'] and seg['source'] not in ('', '.', '..'), 'invalid source identifier')
        require(isinstance(seg.get('sha256'), str) and HEX.fullmatch(seg['sha256']), 'invalid source hash')
        require(type(seg.get('startup_end')) is int and type(seg.get('body_end')) is int and 0 < seg['startup_end'] < seg['body_end'], 'invalid reviewed ranges')
        require(type(seg.get('insertion_after_layer')) is int and seg['insertion_after_layer'] >= 1, 'invalid insertion layer')
        require(seg.get('adapter') in ('reviewed_ranges', 'orca'), 'invalid slicer adapter')
        require(isinstance(seg.get('layer_count'), int) and seg['layer_count'] > seg['insertion_after_layer'], 'invalid layer metadata')
        require(isinstance(seg.get('thumbnails'), list), 'missing thumbnail references')
        require(all(key in seg for key in ('slicer_version', 'transition', 'symbolic_transition', 'advance_after_mm')), 'missing segment fields')
        if seg['transition'] is not None:
            from .transitions import symbolic_transition
            require(seg['symbolic_transition'] == symbolic_transition(seg['transition']), 'symbolic transition mismatch')
        else:
            require(seg['symbolic_transition'] is None, 'unexpected symbolic transition')
        advance = seg.get('advance_after_mm')
        require((index == len(segments) and advance is None) or
                (index < len(segments) and type(advance) in (float, int) and math.isfinite(advance) and advance > 0) or
                (index < len(segments) and advance is None and isinstance(seg.get('transition'), dict) and seg['transition'].get('physically_verified') is False), 'invalid advance')
        require(sid in source_paths, 'missing source path for ' + sid)
        with Path(source_paths[sid]).open('rb') as stream:
            data = stream.read(16 * 1024 * 1024 + 1)
        require(len(data) <= 16 * 1024 * 1024 and _hash(data) == seg['sha256'], 'source hash mismatch for ' + sid)
    checkpoints = manifest.get('checkpoints')
    require(isinstance(checkpoints, list) and len(checkpoints) == 2 * len(segments) - 1, 'invalid checkpoint count')
    expected = []
    for i in range(1, len(segments) + 1):
        expected.append(('insert_%d' % i, i, 'insertion'))
        if i < len(segments):
            expected.append(('reposition_%d' % i, i, 'reposition'))
    lines = artifact.decode('utf-8').splitlines()
    last = 0
    for checkpoint, (cid, segment, kind) in zip(checkpoints, expected):
        require(isinstance(checkpoint, dict) and checkpoint.get('id') == cid and checkpoint.get('segment') == segment and checkpoint.get('type') == kind, 'invalid checkpoint reference or order')
        n = checkpoint.get('after_output_line')
        require(type(n) is int and last < n <= len(lines) and lines[n - 1] == '; OCP CHECKPOINT ' + cid, 'checkpoint location mismatch')
        if kind == 'reposition':
            require(checkpoint.get('advance_mm') == segments[segment - 1].get('advance_after_mm'), 'checkpoint advance mismatch')
        last = n
    return True
