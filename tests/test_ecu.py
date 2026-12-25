"""Tests of the ECU alone. Requests and answers are written as hex, as in the standard."""

import pytest

from uds.ecu import Ecu, key_for


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def ecu(clock):
    return Ecu(clock=clock)


def ask(ecu, request):
    answer = ecu.answer(bytes.fromhex(request))
    return None if answer is None else answer.hex(" ")


def unlock(ecu):
    ask(ecu, "10 03")
    seed = ecu.answer(b"\x27\x01")[2:]
    assert ecu.answer(b"\x27\x02" + key_for(seed)) == b"\x67\x02"


@pytest.mark.parametrize("request_, answer", [
    ("22 01 00", "62 01 00 03 20"),           # idle speed 0x0320 = 800
    ("19 02 FF", "59 02 09 01 17 00 08 03 01 00 09"),
    ("19 02 01", "59 02 09 03 01 00 09"),     # only faults that are there right now
    ("3E 00", "7e 00"),
    ("3E 80", None),                          # no answer wanted
    ("85 02", "7f 85 11"),                    # service not supported
    ("10 02", "7f 10 12"),                    # sub-function not supported
    ("22 01", "7f 22 13"),                    # wrong length
    ("22 12 34", "7f 22 31"),                 # unknown data
    ("27 01", "7f 27 7f"),                    # needs the extended session
])
def test_answers(ecu, request_, answer):
    assert ask(ecu, request_) == answer


def test_clearing_faults(ecu):
    ecu.engine_running = True
    assert ask(ecu, "14 FF FF FF") == "7f 14 22"  # not while the engine is running
    ecu.engine_running = False
    assert ask(ecu, "14 FF FF FF") == "54"
    assert ask(ecu, "19 02 FF") == "59 02 09"


def test_writing_needs_session_and_key(ecu):
    assert ask(ecu, "2E 01 00 03 84") == "7f 2e 7f"
    ask(ecu, "10 03")
    assert ask(ecu, "2E 01 00 03 84") == "7f 2e 33"
    unlock(ecu)
    assert ask(ecu, "2E 01 00 03 84") == "6e 01 00"
    assert ask(ecu, "22 01 00") == "62 01 00 03 84"
    assert ask(ecu, "2E 01 00 FF FF") == "7f 2e 31"  # 65535 rpm is out of range


def test_three_wrong_keys_lock_the_ecu(ecu, clock):
    ask(ecu, "10 03")
    for expected in ("7f 27 35", "7f 27 35", "7f 27 36"):
        seed = ecu.answer(b"\x27\x01")[2:]
        wrong = bytes([key_for(seed)[0] ^ 1, key_for(seed)[1]])
        assert ecu.answer(b"\x27\x02" + wrong).hex(" ") == expected
    assert ask(ecu, "27 01") == "7f 27 37"
    # Keep the session alive while waiting.
    for _ in range(3):
        clock.now += 4
        ask(ecu, "3E 80")
    unlock(ecu)


def test_a_seed_works_only_once(ecu):
    ask(ecu, "10 03")
    seed = ecu.answer(b"\x27\x01")[2:]
    wrong = bytes([key_for(seed)[0] ^ 1, key_for(seed)[1]])
    ecu.answer(b"\x27\x02" + wrong)
    assert ecu.answer(b"\x27\x02" + key_for(seed)).hex(" ") == "7f 27 24"


def test_session_ends_without_requests(ecu, clock):
    unlock(ecu)
    clock.now += 6
    assert ask(ecu, "2E 01 00 03 84") == "7f 2e 7f"
