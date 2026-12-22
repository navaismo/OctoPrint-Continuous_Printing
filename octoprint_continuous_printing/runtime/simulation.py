"""Deterministic bounded queues for simulation only; never communicates with a printer."""
from collections import deque
from dataclasses import dataclass
from ..core.modal_state import State, apply
from ..core.parser import parse


class SimulationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Packet:
    sequence: int
    kind: str
    payload: str
    epoch: int
    region: str = 'body'


class FakeHost:
    """Separate host and firmware queues, with explicit completion and acknowledgements."""
    def __init__(self, capacity=8):
        if type(capacity) is not int or capacity < 1:
            raise ValueError('capacity must be a positive integer')
        self.capacity = capacity
        self.host_queue = deque()
        self.firmware_queue = deque()
        self.completed = []
        self.transmitted = []
        self._next = 1
        self._epoch = 0
        self._barriers = {}
        self._resends = set()
        self.connected = True
        self.closed = False
        self._permit = None
        self._sealed = False
        self._restoration = deque()
        self.profile = None
        self.state = State()

    def claim(self):
        if self._permit is not None or self.closed:
            raise SimulationError('host is already owned or closed')
        self._permit = object()
        return self._permit

    def seal(self, permit):
        if permit is not self._permit or permit is None:
            raise SimulationError('host ownership required')
        self._sealed = True

    def open_gate(self, permit):
        if permit is not self._permit or permit is None or self.closed:
            raise SimulationError('host ownership required')
        self._sealed = False

    def configure(self, profile, permit):
        if permit is not self._permit or permit is None or self.profile is not None:
            raise SimulationError('host ownership or profile invalid')
        self.profile = profile

    def authorize_restoration(self, commands, permit):
        if permit is not self._permit or permit is None or not self._sealed or self.closed or self._restoration:
            raise SimulationError('restoration authorization requires a sealed owned host')
        self._restoration = deque(commands)

    def enqueue(self, kind, payload, permit=None, region='body'):
        if not self.connected or self.closed:
            raise SimulationError('host is unavailable')
        if permit is None or permit is not self._permit:
            raise SimulationError('host ownership required')
        if kind not in ('command', 'restoration', 'barrier') or not isinstance(payload, str):
            raise SimulationError('invalid simulated packet')
        if self._sealed and kind == 'command':
            raise SimulationError('checkpoint gate is closed')
        if kind == 'restoration' and (not self._sealed or not self._restoration or self._restoration[0] != payload):
            raise SimulationError('restoration command not authorized')
        if len(self.host_queue) >= self.capacity:
            return None
        if kind == 'restoration':
            self._restoration.popleft()
        packet = Packet(self._next, kind, payload, self._epoch, region)
        self._next += 1
        self.host_queue.append(packet)
        if kind == 'barrier':
            self._barriers[packet.sequence] = packet
        return packet.sequence

    def transmit_one(self):
        if not self.connected or self.closed:
            raise SimulationError('host is unavailable')
        if not self.host_queue or len(self.firmware_queue) >= self.capacity:
            return None
        packet = self.host_queue.popleft()
        self.firmware_queue.append(packet)
        self.transmitted.append(packet)
        return packet

    def complete_one(self):
        if not self.connected or self.closed:
            raise SimulationError('host is unavailable')
        if not self.firmware_queue:
            return None
        packet = self.firmware_queue.popleft()
        if packet.sequence in self._resends:
            self.firmware_queue.appendleft(packet)
            return None
        if packet.kind in ('command', 'restoration') and self.profile is not None:
            apply(self.state, parse(packet.payload)[0], self.profile, packet.region)
        self.completed.append(packet)
        return packet

    def request_resend(self, sequence):
        if not any(p.sequence == sequence for p in self.firmware_queue):
            raise SimulationError('resend target is not in flight')
        self._resends.add(sequence)

    def resolve_resend(self, sequence):
        if sequence not in self._resends:
            raise SimulationError('unknown resend')
        self._resends.remove(sequence)

    def barrier_complete(self, sequence):
        packet = self._barriers.get(sequence)
        return bool(packet and packet.epoch == self._epoch and packet in self.completed and
                    not self._resends and all(p.sequence > sequence for p in self.host_queue) and
                    all(p.sequence > sequence for p in self.firmware_queue))

    def close(self):
        self.closed = True
        self._epoch += 1
        self.host_queue.clear()
        self.firmware_queue.clear()
        self._resends.clear()
        self._restoration.clear()

    def disconnect(self):
        self.connected = False
        self.close()
