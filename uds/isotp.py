"""ISO-TP (ISO 15765-2): sends messages of up to 4095 bytes over CAN, 8 bytes at a time.

Frame types, by the first half of the first byte:
  0  single frame       the whole message fits (up to 7 bytes)
  1  first frame        total length and the first 6 bytes
  2  consecutive frame  a counter from 0 to 15 and up to 7 more bytes
  3  flow control       the receiver says: go on, wait or stop
"""

import time

import can

MAX_LENGTH = 4095
TIMEOUT = 1.0
PADDING = 0xCC


class IsoTpError(Exception):
    pass


class IsoTp:
    """One side of a conversation. It sends with one CAN ID and listens to another one."""

    def __init__(self, bus: can.BusABC, send_id: int, receive_id: int):
        self.bus = bus
        self.send_id = send_id
        self.receive_id = receive_id

    def _send_frame(self, data: bytes) -> None:
        self.bus.send(can.Message(arbitration_id=self.send_id, is_extended_id=False,
                                  data=data.ljust(8, bytes([PADDING]))))

    def _receive_frame(self, timeout: float) -> bytes | None:
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            frame = self.bus.recv(left)
            if frame is not None and frame.arbitration_id == self.receive_id and frame.dlc == 8:
                return bytes(frame.data)
        return None

    def send(self, message: bytes) -> None:
        if not 0 < len(message) <= MAX_LENGTH:
            raise IsoTpError(f"cannot send {len(message)} bytes")
        if len(message) <= 7:
            self._send_frame(bytes([len(message)]) + message)
            return

        self._send_frame((0x1000 | len(message)).to_bytes(2, "big") + message[:6])
        rest = message[6:]
        chunks = [rest[i:i + 7] for i in range(0, len(rest), 7)]
        left_in_block = 0  # 0 means: ask the receiver before sending more
        unlimited = False
        for number, chunk in enumerate(chunks, start=1):
            if left_in_block == 0 and not unlimited:
                left_in_block, pause = self._wait_for_go()
                unlimited = left_in_block == 0
            self._send_frame(bytes([0x20 | number % 16]) + chunk)
            left_in_block -= not unlimited
            time.sleep(pause)

    def _wait_for_go(self) -> tuple[int, float]:
        """Returns how many frames may follow (0 = all) and the pause between them in seconds."""
        for _ in range(10):
            frame = self._receive_frame(TIMEOUT)
            if frame is None:
                raise IsoTpError("the receiver does not answer")
            if frame[0] == 0x30:
                # Up to 0x7F are milliseconds. The special values above are treated as 1 ms.
                pause = frame[2] / 1000 if frame[2] <= 0x7F else 0.001
                return frame[1], pause
            if frame[0] != 0x31:  # 0x31 means wait
                raise IsoTpError("the receiver refused the message")
        raise IsoTpError("the receiver was busy for too long")

    def receive(self, timeout: float) -> bytes | None:
        """Returns the next message, or None if nothing arrives in time."""
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            frame = self._receive_frame(left)
            if frame is None:
                return None
            kind = frame[0] >> 4
            if kind == 0 and 1 <= frame[0] <= 7:
                return frame[1:1 + frame[0]]
            if kind == 1:
                return self._receive_rest(frame)
            # Anything else does not start a message, so it is ignored.
        return None

    def _receive_rest(self, first: bytes) -> bytes:
        length = int.from_bytes(first[:2], "big") & 0xFFF
        if length <= 7:
            raise IsoTpError("first frame with a wrong length")
        message = first[2:]
        self._send_frame(bytes([0x30, 0, 0]))  # go on, send everything, no pause
        number = 1
        while len(message) < length:
            frame = self._receive_frame(TIMEOUT)
            if frame is None:
                raise IsoTpError("the message stopped in the middle")
            if frame[0] != 0x20 | number % 16:
                raise IsoTpError("a frame is missing or in the wrong order")
            message += frame[1:]
            number += 1
        return message[:length]
