"""Loopback on private ephemeral ports. Pass a trusted v140 sidecar file."""
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading
import time

import numpy as np


def rpc(sock, op, payload):
    def read(n):
        data = sock.recv(n, socket.MSG_WAITALL)
        assert len(data) == n
        return data

    sock.sendall(struct.pack("<II", op, len(payload)))
    sock.sendall(payload)
    return read(struct.unpack("<I", read(4))[0])


def measure(addr):
    def connect():
        sock = socket.create_connection(addr)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return sock

    req9 = struct.pack("<13f4I", 0, 0, 0, 0, 0, 0, 500, 0, 500, -4600, 3000, 0, 120,
                       65536, 64, 8, 1337)
    with connect() as load, connect() as ts:
        reference = rpc(load, 9, req9)[4:]
        assert len(reference) == 8 + 8 * (12 + 256)
        stop = threading.Event()
        counts = []

        def saturate():
            n = 0
            while not stop.is_set():
                assert rpc(load, 9, req9)[4:] == reference
                n += 1
            counts.append(n)

        n = 50000
        rows = b"".join(struct.pack("<IfffIIII", i, 2, 3, 3, i, i % 33, 1, 0x51404000)
                        for i in range(n))

        def request(reset, num):
            return struct.pack("<Q8I", 141, reset, n, num, 0, 0, 64, 0, 0) + rows[:32*num]

        rpc(ts, 10, request(1, n))
        req = request(0, 441)
        def stats():
            return json.loads(rpc(ts, 6, b""))["op10_thompson_batch"]

        for busy in (False, True):
            if busy:
                thread = threading.Thread(target=saturate)
                thread.start()
            samples = []
            try:
                for i in range(420):
                    if i == 20:
                        before = stats()
                    start = time.perf_counter_ns()
                    reply = rpc(ts, 10, req)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    us, k, eligible = struct.unpack_from("<III", reply)
                    assert (k, eligible) == (64, n)
                    if i >= 20:
                        samples.append((elapsed, us / 1000, elapsed - us / 1000))
            finally:
                if busy:
                    stop.set()
                    thread.join()
                    assert counts and counts[0] > 0
            after = stats()
            assert after["calls"] - before["calls"] == len(samples)
            for key in ("total_queue_ms", "total_update_ms"):
                if key in after:
                    print(f"{key} mean {(after[key] - before[key])/len(samples):.3f}")
            print(f"{busy=} {counts=} RTT / handler / residual ms (mean, p50, p95, p99)")
            print(np.vstack((np.mean(samples, axis=0), np.percentile(samples, [50, 95, 99], axis=0))).round(3))
        rpc(ts, 7, b"")
        return reference


def run(script, measure=measure):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        addr = probe.getsockname()
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "tools"))
    with subprocess.Popen([sys.executable, "-P", script, "--port", str(addr[1])],
                          stdout=subprocess.PIPE, text=True, env=env) as server:
        try:
            for line in server.stdout:
                if "Listening on" in line:
                    print(script, line.strip())
                    result = measure(addr)
                    server.wait(timeout=15)
                    return result
            raise RuntimeError("sidecar exited before listen")
        finally:
            if server.poll() is None:
                server.terminate()


if __name__ == "__main__":
    baseline = run(sys.argv[1])
    for script in sys.argv[2:]:
        assert run(script) == baseline
    assert run(Path(__file__).with_name("venturi_gpu_sidecar.py")) == baseline
