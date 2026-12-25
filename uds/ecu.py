"""A simulated engine control unit that answers UDS requests (ISO 14229)."""

import secrets
import time
from dataclasses import dataclass, field

DEFAULT_SESSION, EXTENDED_SESSION = 1, 3
SESSION_TIMEOUT = 5.0  # seconds without a request, then back to the default session
LOCK_TIME = 10.0       # seconds of waiting after three wrong keys

VIN, IDLE_SPEED = 0xF190, 0x0100  # data identifiers

# Negative response codes: why a request was refused.
SERVICE_NOT_SUPPORTED = 0x11
SUBFUNCTION_NOT_SUPPORTED = 0x12
WRONG_LENGTH = 0x13
CONDITIONS_NOT_CORRECT = 0x22
SEQUENCE_ERROR = 0x24
OUT_OF_RANGE = 0x31
SECURITY_ACCESS_DENIED = 0x33
INVALID_KEY = 0x35
TOO_MANY_ATTEMPTS = 0x36
DELAY_NOT_EXPIRED = 0x37
NOT_IN_THIS_SESSION = 0x7F


class Refused(Exception):
    def __init__(self, code: int):
        self.code = code


def key_for(seed: bytes) -> bytes:
    """Toy calculation. Real ECUs keep theirs secret, and it is far more complicated."""
    return ((int.from_bytes(seed, "big") ^ 0x5A5A) + 0x1234 & 0xFFFF).to_bytes(2, "big")


@dataclass
class Ecu:
    engine_running: bool = False
    data: dict[int, bytes] = field(default_factory=lambda: {
        VIN: b"TESTV1N0000000001",
        IDLE_SPEED: (800).to_bytes(2, "big"),
    })
    # Fault code -> status. 0x09 means: failing right now and confirmed. 0x08: only confirmed.
    faults: dict[int, int] = field(default_factory=lambda: {
        0x030100: 0x09,  # P0301, misfire in cylinder 1
        0x011700: 0x08,  # P0117, coolant temperature sensor too low
    })
    clock: callable = time.monotonic

    def __post_init__(self):
        self.session = DEFAULT_SESSION
        self.unlocked = False
        self._seed = None
        self._wrong_keys = 0
        self._locked_until = 0.0
        self._last_request = self.clock()

    def answer(self, request: bytes) -> bytes | None:
        """Returns the response, or None if the tester asked for no answer."""
        now = self.clock()
        if self.session != DEFAULT_SESSION and now - self._last_request > SESSION_TIMEOUT:
            self._change_session(DEFAULT_SESSION)
        self._last_request = now

        services = {0x10: self._session_control, 0x14: self._clear_faults, 0x19: self._read_faults,
                    0x22: self._read_data, 0x27: self._security_access, 0x2E: self._write_data,
                    0x3E: self._tester_present}
        service = request[0]
        try:
            if service not in services:
                raise Refused(SERVICE_NOT_SUPPORTED)
            response = services[service](request[1:])
        except Refused as refused:
            return bytes([0x7F, service, refused.code])
        if response is None:
            return None
        return bytes([service + 0x40]) + response  # a positive answer is always the service + 0x40

    def _change_session(self, session: int) -> None:
        self.session = session
        self.unlocked = False
        self._seed = None

    def _session_control(self, data: bytes) -> bytes:
        need_length(data, 1)
        if data[0] not in (DEFAULT_SESSION, EXTENDED_SESSION):
            raise Refused(SUBFUNCTION_NOT_SUPPORTED)
        self._change_session(data[0])
        # The ECU promises to answer within 50 ms, or within 5 s if it asks for more time.
        return bytes([data[0]]) + (50).to_bytes(2, "big") + (500).to_bytes(2, "big")

    def _tester_present(self, data: bytes) -> bytes | None:
        need_length(data, 1)
        if data[0] == 0x80:  # "I am still here, no need to answer"
            return None
        if data[0] != 0:
            raise Refused(SUBFUNCTION_NOT_SUPPORTED)
        return data

    def _read_data(self, data: bytes) -> bytes:
        need_length(data, 2)
        identifier = int.from_bytes(data, "big")
        if identifier not in self.data:
            raise Refused(OUT_OF_RANGE)
        return data + self.data[identifier]

    def _write_data(self, data: bytes) -> bytes:
        if self.session != EXTENDED_SESSION:
            raise Refused(NOT_IN_THIS_SESSION)
        if len(data) < 3:
            raise Refused(WRONG_LENGTH)
        identifier, value = int.from_bytes(data[:2], "big"), data[2:]
        if identifier != IDLE_SPEED:
            raise Refused(OUT_OF_RANGE)
        if not self.unlocked:
            raise Refused(SECURITY_ACCESS_DENIED)
        need_length(value, 2)
        if not 600 <= int.from_bytes(value, "big") <= 1200:
            raise Refused(OUT_OF_RANGE)
        self.data[identifier] = value
        return data[:2]

    def _read_faults(self, data: bytes) -> bytes:
        if not data:
            raise Refused(WRONG_LENGTH)
        if data[0] != 0x02:  # only "report faults by status mask"
            raise Refused(SUBFUNCTION_NOT_SUPPORTED)
        need_length(data, 2)
        found = b"".join(code.to_bytes(3, "big") + bytes([status])
                         for code, status in sorted(self.faults.items()) if status & data[1])
        return bytes([0x02, 0x09]) + found  # 0x09: the status bits this ECU uses

    def _clear_faults(self, data: bytes) -> bytes:
        need_length(data, 3)
        if self.engine_running:
            raise Refused(CONDITIONS_NOT_CORRECT)
        group = int.from_bytes(data, "big")
        if group == 0xFFFFFF:
            self.faults.clear()
        elif group in self.faults:
            del self.faults[group]
        else:
            raise Refused(OUT_OF_RANGE)
        return b""

    def _security_access(self, data: bytes) -> bytes:
        if self.session != EXTENDED_SESSION:
            raise Refused(NOT_IN_THIS_SESSION)
        if not data:
            raise Refused(WRONG_LENGTH)
        if data[0] == 1:  # the tester asks for a random number, the seed
            need_length(data, 1)
            if self.clock() < self._locked_until:
                raise Refused(DELAY_NOT_EXPIRED)
            # A seed of zero tells the tester that the ECU is already unlocked.
            self._seed = None if self.unlocked else (secrets.randbelow(0xFFFF) + 1).to_bytes(2, "big")
            return data + (self._seed or b"\0\0")
        if data[0] == 2:  # the tester sends the key that belongs to the seed
            need_length(data, 3)
            if self._seed is None:
                raise Refused(SEQUENCE_ERROR)
            seed, self._seed = self._seed, None  # each seed works only once
            if data[1:] == key_for(seed):
                self.unlocked, self._wrong_keys = True, 0
                return data[:1]
            self._wrong_keys += 1
            if self._wrong_keys >= 3:
                self._wrong_keys = 0
                self._locked_until = self.clock() + LOCK_TIME
                raise Refused(TOO_MANY_ATTEMPTS)
            raise Refused(INVALID_KEY)
        raise Refused(SUBFUNCTION_NOT_SUPPORTED)


def need_length(data: bytes, length: int) -> None:
    if len(data) != length:
        raise Refused(WRONG_LENGTH)
