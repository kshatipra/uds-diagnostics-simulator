"""Connects the ECU to a CAN bus and answers requests in the background."""

import threading

import can

from uds.ecu import Ecu
from uds.isotp import IsoTp, IsoTpError

REQUEST_ID, RESPONSE_ID = 0x7E0, 0x7E8  # the usual CAN IDs for the engine control unit


class EcuServer:
    def __init__(self, ecu: Ecu, bus: can.BusABC):
        self.ecu = ecu
        self.link = IsoTp(bus, RESPONSE_ID, REQUEST_ID)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                request = self.link.receive(timeout=0.1)
                response = self.ecu.answer(request) if request else None
                if response:
                    self.link.send(response)
            except IsoTpError:
                pass  # a broken message gets no answer, the tester will try again

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join()
