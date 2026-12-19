#!/usr/bin/env python3
"""Run the VoiceForge engine sidecar.

Dev:      python3 engine/run_server.py
Installed: python.exe run_server.py --port <free> --data-dir <app-data>
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from voiceforge_engine.server import main

if __name__ == "__main__":
    main(sys.argv[1:])
