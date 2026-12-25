# UDS diagnostics simulator

When a workshop plugs a tester into a car, the two speak UDS (Unified Diagnostic Services, ISO 14229). This project has both sides: a simulated engine control unit (ECU) and a tester that reads and clears its fault codes. They talk over a virtual CAN bus, so no hardware is needed.

Needs Python 3.12 or newer.

```
pip install -r requirements.txt
python demo.py
```

```
VIN: TESTV1N0000000001
fault P0117, stored
fault P0301, active
faults after clearing: 0
changing the idle speed was refused: not possible in this session
idle speed after unlocking: 900 rpm
```

`python demo.py --frames` also shows the raw CAN frames. The first four are the question for the VIN and its answer:

```
tester 7E0  03 22 f1 90 cc cc cc cc
ECU    7E8  10 14 62 f1 90 54 45 53
tester 7E0  30 00 00 cc cc cc cc cc
ECU    7E8  21 54 56 31 4e 30 30 30
```

`22` means "read data" and `f1 90` is the number for the VIN. The answer repeats the service number plus 0x40, so `62`. It has 20 bytes (`14` in hex), but a CAN frame only holds 8. That's why it is split up, and why the tester sends `30` in between, which means "go on".

## What the ECU can do

| Service | Meaning |
|---|---|
| 10 | change the session |
| 14 | clear fault codes, only while the engine is off |
| 19 02 | read fault codes |
| 22 | read a value |
| 27 | unlock with a key |
| 2E | write a value, only in the extended session and after unlocking |
| 3E | "I'm still here", keeps the session open |

If a request isn't allowed, the ECU answers `7F` with a reason. After three wrong keys it blocks further attempts for ten seconds.

## The code

- `uds/isotp.py`: splits long messages into CAN frames and puts them together again (ISO-TP, ISO 15765-2)
- `uds/ecu.py`: the ECU's answers
- `uds/tester.py`: the workshop side
- `uds/server.py`: connects the ECU to the bus

Tests: `pytest`

## Limits

Only a small part of UDS is here. The key calculation is a toy, and real manufacturers keep theirs secret. Nothing in this project was tested on a real car.
