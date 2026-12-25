"""A short workshop visit. With --frames it also lists every CAN frame."""

import sys

import can

from uds.ecu import IDLE_SPEED, VIN, Ecu
from uds.isotp import IsoTp
from uds.server import REQUEST_ID, RESPONSE_ID, EcuServer
from uds.tester import DiagnosticTester, Rejected


def main() -> None:
    # A virtual bus inside this program. No CAN hardware is needed.
    with (can.Bus("car", interface="virtual") as ecu_bus,
          can.Bus("car", interface="virtual") as tester_bus,
          can.Bus("car", interface="virtual") as listen_bus,  # only hears what the others send
          EcuServer(Ecu(), ecu_bus)):
        tester = DiagnosticTester(IsoTp(tester_bus, REQUEST_ID, RESPONSE_ID))

        print("VIN:", tester.read(VIN).decode())
        for name, active in tester.faults():
            print(f"fault {name}, {'active' if active else 'stored'}")
        tester.clear_faults()
        print("faults after clearing:", len(tester.faults()))

        try:
            tester.write(IDLE_SPEED, (900).to_bytes(2, "big"))
        except Rejected as reason:
            print("changing the idle speed was refused:", reason)
        tester.start_extended_session()
        tester.unlock()
        tester.write(IDLE_SPEED, (900).to_bytes(2, "big"))
        print("idle speed after unlocking:", int.from_bytes(tester.read(IDLE_SPEED), "big"), "rpm")

        if "--frames" in sys.argv:
            while frame := listen_bus.recv(timeout=0.1):
                sender = "tester" if frame.arbitration_id == REQUEST_ID else "ECU"
                print(f"{sender:6} {frame.arbitration_id:X}  {frame.data.hex(' ')}")


if __name__ == "__main__":
    main()
