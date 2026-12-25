"""The workshop side: sends requests and turns the answers into something readable."""

from uds.ecu import key_for
from uds.isotp import IsoTp

REASONS = {
    0x11: "service not supported", 0x12: "sub-function not supported", 0x13: "wrong message length",
    0x22: "conditions not correct", 0x24: "wrong order of requests", 0x31: "request out of range",
    0x33: "security access denied", 0x35: "invalid key", 0x36: "too many attempts",
    0x37: "wait before the next attempt", 0x7F: "not possible in this session",
}


class Rejected(Exception):
    """The ECU answered, but with no."""


def fault_name(code: bytes) -> str:
    """The first two bytes are the code a workshop knows, for example 03 01 is P0301."""
    letter = "PCBU"[code[0] >> 6]
    return f"{letter}{code[0] >> 4 & 3}{code[0] & 0xF:X}{code[1]:02X}"


class DiagnosticTester:
    def __init__(self, link: IsoTp, timeout: float = 1.0):
        self.link = link
        self.timeout = timeout

    def request(self, *parts: int | bytes) -> bytes:
        """Sends one request and returns the answer without the service number."""
        message = b"".join(bytes([part]) if isinstance(part, int) else part for part in parts)
        self.link.send(message)
        answer = self.link.receive(self.timeout)
        if answer is None:
            raise TimeoutError("the ECU does not answer")
        if len(answer) == 3 and answer[:2] == bytes([0x7F, message[0]]):
            raise Rejected(REASONS.get(answer[2], f"code 0x{answer[2]:02X}"))
        if answer[0] != message[0] + 0x40:
            raise ValueError(f"unexpected answer {answer.hex(' ')}")
        return answer[1:]

    def start_extended_session(self) -> None:
        self.request(0x10, 0x03)

    def read(self, identifier: int) -> bytes:
        return self.request(0x22, identifier.to_bytes(2, "big"))[2:]

    def write(self, identifier: int, value: bytes) -> None:
        self.request(0x2E, identifier.to_bytes(2, "big"), value)

    def unlock(self) -> None:
        seed = self.request(0x27, 0x01)[1:]
        if any(seed):  # all zeros: already unlocked
            self.request(0x27, 0x02, key_for(seed))

    def faults(self) -> list[tuple[str, bool]]:
        """Fault codes, each with True if the fault is there right now."""
        data = self.request(0x19, 0x02, 0xFF)[2:]
        entries = [data[i:i + 4] for i in range(0, len(data), 4)]
        return [(fault_name(entry), bool(entry[3] & 1)) for entry in entries]

    def clear_faults(self) -> None:
        self.request(0x14, b"\xff\xff\xff")
