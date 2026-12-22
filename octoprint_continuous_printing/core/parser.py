"""Strict, lossless line parser for a small conventional G-code subset."""
from dataclasses import dataclass
import math
import re
from typing import Dict, Optional

COMMAND = re.compile(r'^([GM]\d+)(?=\s|[A-Z]|$)', re.I)
PARAM = re.compile(r'([A-Z])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))', re.I)


class ValidationError(ValueError):
    pass


@dataclass(frozen=True)
class Line:
    number: int
    raw: str
    command: Optional[str]
    params: Dict[str, float]
    comment: str
    text: str = ''


def parse(text):
    result = []
    for number, raw in enumerate(text.splitlines(), 1):
        code, _, comment = raw.partition(';')
        code = code.strip()
        if not code:
            result.append(Line(number, raw, None, {}, comment.strip()))
            continue
        match = COMMAND.match(code)
        if not match:
            raise ValidationError('line %d: invalid or unsupported syntax' % number)
        command = match.group(1).upper()
        rest = code[match.end():]
        if command == 'M117':
            if rest and not rest[0].isspace():
                raise ValidationError('line %d: message must be separated by whitespace' % number)
            result.append(Line(number, raw, command, {}, comment.strip(), rest.strip()))
            continue
        rest = rest.upper()
        params = {}
        while rest.strip():
            if not rest[0].isspace():
                raise ValidationError('line %d: parameters must be separated by whitespace' % number)
            rest = rest.lstrip()
            p = PARAM.match(rest)
            if not p:
                flag = re.match(r'^([XYZE])(?=\s|$)', rest) if command == 'M84' else None
                if flag and flag.group(1) not in params:
                    params[flag.group(1)] = None
                    rest = rest[flag.end():]
                    continue
                raise ValidationError('line %d: malformed parameter or multiple commands' % number)
            key = p.group(1).upper()
            value = float(p.group(2))
            if key in ('G', 'M', 'N') or key in params or not math.isfinite(value):
                raise ValidationError('line %d: duplicate or nonfinite parameter' % number)
            params[key] = value
            rest = rest[p.end():]
        result.append(Line(number, raw, command, params, comment.strip()))
    return result
