"""Test-only barrier identity model. Never authorizes an OctoPrint session."""
from dataclasses import dataclass
import re
import secrets


@dataclass(frozen=True)
class BarrierIdentity:
    session: str
    job: str
    checkpoint: str
    sequence: int
    generation: int
    nonce: str

    @classmethod
    def create(cls, session, job, checkpoint, sequence, generation):
        if not all(isinstance(v, str) and v for v in (session, job, checkpoint)):
            raise ValueError('session, job and checkpoint are required')
        if type(sequence) is not int or sequence < 1 or type(generation) is not int or generation < 1:
            raise ValueError('sequence and connection generation must be positive')
        return cls(session, job, checkpoint, sequence, generation, secrets.token_hex(16))

    @property
    def token(self):
        # Context stays in a local registry; the compact nonce leaves room for N/checksum framing.
        return 'OCP_BARRIER_' + self.nonce


class CandidateGuard:
    """Model identity and replay checks; external ownership/order proof is mandatory."""
    def __init__(self, session, job, generation):
        self.session, self.job, self.generation = session, job, generation
        self.next_sequence = 1
        self.pending = None
        self.stage = 'IDLE'
        self.completed = set()

    def arm(self, identity):
        if self.stage != 'IDLE' or not isinstance(identity, BarrierIdentity):
            raise ValueError('only one pending barrier is permitted')
        if ((identity.session, identity.job, identity.generation, identity.sequence) !=
                (self.session, self.job, self.generation, self.next_sequence)):
            raise ValueError('wrong session, job, sequence or connection generation')
        if identity.token in self.completed or not re.fullmatch(r'[0-9a-f]{32}', identity.nonce):
            raise ValueError('invalid or reused nonce')
        self.pending, self.stage = identity, 'ARMED'

    def observe_sent(self, command):
        if self.stage == 'ARMED' and command == 'M400':
            self.stage = 'DRAIN_SENT'
        elif self.stage == 'DRAIN_SENT' and command == 'M118 ' + self.pending.token:
            self.stage = 'MARKER_SENT'
        else:
            raise ValueError('unexpected or out-of-order command')

    def receive(self, line, generation, *, ownership_proven, ordering_proven):
        if line in self.completed:
            return 'DUPLICATE'
        if generation != self.generation or self.pending is None:
            return 'STALE_OR_UNEXPECTED'
        if line != self.pending.token:
            return 'UNRELATED_OR_FORGED'
        if self.stage != 'MARKER_SENT':
            return 'OUT_OF_ORDER'
        if ownership_proven is not True or ordering_proven is not True:
            return 'UNPROVEN_OWNERSHIP_OR_ORDER'
        self.completed.add(line)
        self.pending = None
        self.next_sequence += 1
        self.stage = 'IDLE'
        return 'CANDIDATE_ONLY'

    def invalidate(self):
        self.pending = None
        self.generation += 1
        self.stage = 'INVALIDATED'
