#!/usr/bin/env python3
"""Venturi CLI entrypoint (formerly OSS2 / oss2_cli.py).

Forwards seamlessly to oss2_cli.py in the same directory so both
`python3 tools/venturi_cli.py ...` and `python3 tools/oss2_cli.py ...`
work identically with automatic venv re-exec and full backward compatibility.
"""
import os
import sys

_TARGET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "oss2_cli.py")
os.execv(sys.executable, [sys.executable, _TARGET] + sys.argv[1:])
