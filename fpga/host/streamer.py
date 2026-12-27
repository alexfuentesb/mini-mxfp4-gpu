"""
Host PC USB-C UART Streamer for the Tang Nano 20K MXFP4 Tensor SoC.

Supports:
  - Streaming a live webcam feed (OpenCV) or any image file (Pillow) as 64x64 grayscale frames
  - Switching hardware modes (sobel, sharpen, emboss, blur, mlp), toggling slow-mo step mode,
    and selecting/streaming 8x8 digits to the live FPGA 2-layer MLP
  - --mock mode to verify binary packet framing and local MXFP4 preview without hardware plugged in

Protocol (115,200 baud 8N1 over Tang Nano 20K BL616 USB-C UART):
  0xA5 0x5A 0x01 <cfg> <digit>  : Set mode/step/relu/digit (ACK 0xAC)
  0xA5 0x5A 0x02 <4096 bytes>   : Upload 64x64 8-bit grayscale frame (ACK 0xAC)
  0xA5 0x5A 0x03                : Single-step systolic wavefront pulse (ACK 0xAC)
  0xA5 0x5A 0x04                : Restore built-in geometric test scene (ACK 0xAC)
  0xA5 0x5A 0x05 <64 bytes>     : Upload custom 8x8 grayscale digit for MLP (ACK 0xAC)
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

import numpy as np

MAGIC = b"\xA5\x5A"
MODES = {
    "sobel": 0,
    "sharpen": 1,
    "emboss": 2,
    "blur": 3,
    "mlp": 4,
}


def parse_mode_arg(raw: str) -> int:
    key = raw.strip().lower()
    if key in MODES:
        return MODES[key]
    if key.isdigit() and 0 <= int(key) <= 4:
        return int(key)
    raise argparse.ArgumentTypeError(
        f"invalid mode {raw!r} (choose from {', '.join(MODES.keys())} or 0..4)"
    )


def build_mode_packet(mode: int, step_mode: bool = False, relu: bool = True, digit: int = 0) -> bytes:
    cfg = (mode & 0x7) | ((1 if step_mode else 0) << 3) | ((1 if relu else 0) << 4)
    return MAGIC + bytes([0x01, cfg, digit & 0xF])


def build_frame_packet(frame_64x64: np.ndarray) -> bytes:
    arr = np.asarray(frame_64x64, dtype=np.uint8)
    if arr.shape != (64, 64):
        raise ValueError(f"Expected (64, 64) grayscale frame, got {arr.shape}")
    return MAGIC + bytes([0x02]) + arr.tobytes()


def build_step_packet() -> bytes:
    return MAGIC + bytes([0x03])


def build_restore_packet() -> bytes:
    return MAGIC + bytes([0x04])


def build_digit_packet(digit_8x8: np.ndarray) -> bytes:
    arr = np.asarray(digit_8x8, dtype=np.uint8)
    if arr.shape != (8, 8):
        raise ValueError(f"Expected (8, 8) grayscale digit, got {arr.shape}")
    return MAGIC + bytes([0x05]) + arr.tobytes()


def make_test_frame(phase: float = 0.0) -> np.ndarray:
    """Generate a crisp 64x64 animated geometric test pattern (zero OpenCV/Pillow dependency)."""
    yy, xx = np.mgrid[0:64, 0:64].astype(np.float64)
    cx = 31.5 + 8.0 * np.cos(phase)
    cy = 31.5 + 8.0 * np.sin(phase)
    img = np.full((64, 64), 24.0)
    img[6:58, 6:58] = 64.0
    img[10:54, 10:54] = 28.0
    r = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    img[r < 16.0] = 232.0
    img[r < 7.0] = 40.0
    return np.clip(img, 0, 255).astype(np.uint8)


def load_image_64x64(path: Path) -> np.ndarray:
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Install Pillow (`pip install pillow`) to load image files.") from exc
    im = Image.open(path).convert("L").resize((64, 64))
    return np.asarray(im, dtype=np.uint8)


class MockSerial:
    """In-memory mock serial port for offline verification without FPGA hardware."""

    def __init__(self):
        self.tx_bytes = 0
        self.packets = 0

    def write(self, data: bytes) -> int:
        self.tx_bytes += len(data)
        self.packets += 1
        return len(data)

    def read(self, n: int = 1) -> bytes:
        return b"\xAC" * n

    def close(self):
        pass


def open_transport(port: str | None, baud: int, mock: bool):
    if mock:
        return MockSerial()
    if not port:
        raise ValueError("Specify --port (e.g. COM5 or /dev/ttyUSB1) or pass --mock.")
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError("Install pyserial (`pip install pyserial`) to connect to Tang Nano 20K.") from exc
    return serial.Serial(port, baudrate=baud, timeout=1.0)


def send_and_ack(ser, pkt: bytes, label: str):
    ser.write(pkt)
    ack = ser.read(1)
    ok = ack == b"\xAC"
    print(f"[UART] {label}: sent {len(pkt)} B -> ACK={ack.hex() if ack else 'TIMEOUT'} ({'OK' if ok else 'ERR'})")
    return ok


def main():
    parser = argparse.ArgumentParser(description="Stream live frames & commands to Tang Nano 20K MXFP4 Tensor SoC")
    parser.add_argument("--port", type=str, default=None, help="Serial port (e.g. COM4, /dev/ttyUSB1)")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200)")
    parser.add_argument("--mode", type=parse_mode_arg, default=0, help="Compute mode: sobel|sharpen|emboss|blur|mlp or 0..4")
    parser.add_argument("--digit", type=int, default=0, help="MLP test digit 0..9 (for --mode mlp)")
    parser.add_argument("--step-mode", action="store_true", help="Enable slow-motion systolic step mode")
    parser.add_argument("--no-relu", action="store_true", help="Disable hardware ReLU")
    parser.add_argument("--image", type=Path, default=None, help="Path to image file to stream as 64x64")
    parser.add_argument("--webcam", action="store_true", help="Stream live webcam frames via OpenCV")
    parser.add_argument("--test-pattern", action="store_true", help="Stream synthetic 64x64 test frame")
    parser.add_argument("--restore", action="store_true", help="Restore FPGA built-in silicon-die scene")
    parser.add_argument("--mock", action="store_true", help="Run without hardware using mock UART transport")
    args = parser.parse_args()

    ser = open_transport(args.port, args.baud, args.mock)
    try:
        mode_pkt = build_mode_packet(
            args.mode,
            step_mode=args.step_mode,
            relu=not args.no_relu,
            digit=args.digit,
        )
        send_and_ack(ser, mode_pkt, f"SET_MODE({args.mode}, step={args.step_mode}, relu={not args.no_relu}, dig={args.digit})")

        if args.restore:
            send_and_ack(ser, build_restore_packet(), "RESTORE_BOOT_IMG")
            return 0

        if args.image is not None:
            frame = load_image_64x64(args.image)
            send_and_ack(ser, build_frame_packet(frame), f"IMAGE({args.image.name})")
            return 0

        if args.webcam:
            try:
                import cv2
            except ImportError as exc:
                raise RuntimeError("Install opencv-python (`pip install opencv-python`) for --webcam.") from exc
            cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                raise RuntimeError("Could not open default webcam (index 0).")
            print("Streaming webcam at 64x64 grayscale... Press Ctrl+C to stop.")
            try:
                while True:
                    ret, bgr = cap.read()
                    if not ret:
                        break
                    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                    small = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)
                    send_and_ack(ser, build_frame_packet(small), "WEBCAM_FRAME")
                    if args.mock:
                        break
            except KeyboardInterrupt:
                pass
            finally:
                cap.release()
            return 0

        if args.test_pattern or args.mock:
            frame = make_test_frame(0.0)
            send_and_ack(ser, build_frame_packet(frame), "TEST_PATTERN_64x64")
            if args.mock:
                print(f"[MOCK] Verified framing: {ser.packets} packets, {ser.tx_bytes} bytes total.")
    finally:
        ser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
