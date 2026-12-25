"""Tests over the virtual CAN bus."""

import threading
import uuid

import can
import pytest

from uds.ecu import VIN, Ecu
from uds.isotp import IsoTp, IsoTpError
from uds.server import REQUEST_ID, RESPONSE_ID, EcuServer
from uds.tester import DiagnosticTester, Rejected, fault_name


@pytest.fixture
def buses():
    name = str(uuid.uuid4())  # every test gets its own bus
    with can.Bus(name, interface="virtual") as a, can.Bus(name, interface="virtual") as b:
        yield a, b


@pytest.mark.parametrize("length", [1, 7, 8, 13, 14, 200, 4095])
def test_messages_of_any_length_arrive(buses, length):
    sender, receiver = IsoTp(buses[0], 1, 2), IsoTp(buses[1], 2, 1)
    message = bytes(i % 251 for i in range(length))
    received = []
    thread = threading.Thread(target=lambda: received.append(receiver.receive(5)))
    thread.start()
    sender.send(message)
    thread.join()
    assert received == [message]


def test_a_missing_frame_is_noticed(buses):
    receiver = IsoTp(buses[1], 2, 1)
    for data in ("10 14 01 02 03 04 05 06", "22 07 08 09 0A 0B 0C 0D"):  # 21 is missing
        buses[0].send(can.Message(arbitration_id=1, is_extended_id=False, data=bytes.fromhex(data)))
    with pytest.raises(IsoTpError, match="missing"):
        receiver.receive(1)


def test_long_message_without_a_receiver(buses):
    with pytest.raises(IsoTpError, match="does not answer"):
        IsoTp(buses[0], 1, 2).send(bytes(20))


def test_too_long_message(buses):
    with pytest.raises(IsoTpError):
        IsoTp(buses[0], 1, 2).send(bytes(4096))


def test_tester_and_ecu_together(buses):
    tester = DiagnosticTester(IsoTp(buses[1], REQUEST_ID, RESPONSE_ID))
    with EcuServer(Ecu(), buses[0]):
        assert tester.read(VIN) == b"TESTV1N0000000001"
        assert tester.faults() == [("P0117", False), ("P0301", True)]
        tester.clear_faults()
        assert tester.faults() == []
        with pytest.raises(Rejected, match="not possible in this session"):
            tester.write(0x0100, b"\x03\x84")
        tester.start_extended_session()
        tester.unlock()
        tester.unlock()  # a second time does no harm
        tester.write(0x0100, b"\x03\x84")
        assert tester.read(0x0100) == b"\x03\x84"


def test_no_ecu(buses):
    with pytest.raises(TimeoutError):
        DiagnosticTester(IsoTp(buses[1], REQUEST_ID, RESPONSE_ID), timeout=0.1).faults()


@pytest.mark.parametrize("code, name", [("0301", "P0301"), ("4123", "C0123"), ("9A0F", "B1A0F"), ("C100", "U0100")])
def test_fault_names(code, name):
    assert fault_name(bytes.fromhex(code)) == name
