"""
Generates inputs (16x16 geometric image + trained 64->16->10 MLP digit classifier)
and executes BOTH workloads strictly through our simulated Verilog RTL via cocotb
and Icarus Verilog, exporting demo/trace.json and demo/trace_data.js.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import numpy as np
from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TEST = ROOT / "test"
DEMO = ROOT / "demo"


def build_sobel_scene() -> np.ndarray:
    """
    Create a crisp 16x16 grayscale architectural silicon-die & geometric scene
    containing horizontal, vertical, diagonal, and smooth circular edges.
    Values are in [0.0, 4.0] so MXFP4 quantizes smoothly with clear contrast.
    """
    img = np.full((16, 16), 0.25, dtype=np.float64)

    # Outer square die frame (sharp horizontal & vertical edges)
    img[2:14, 2:14] = 1.0
    img[3:13, 3:13] = 0.4

    # Diagonal chevron / diamond core inside the die
    for y in range(16):
        for x in range(16):
            dist_l1 = abs(y - 7.5) + abs(x - 7.5)
            if dist_l1 <= 3.6:
                img[y, x] = 3.6
            elif dist_l1 <= 4.6:
                img[y, x] = 2.0

    # Inner dark core pad
    img[7:9, 7:9] = 0.5

    # Corner alignment fiducials
    img[1, 1] = 3.0
    img[1, 14] = 3.0
    img[14, 1] = 3.0
    img[14, 14] = 3.0
    return img


def build_digit_prototypes() -> np.ndarray:
    """10 crisp 8x8 handwritten-style bitmap prototypes for digits 0..9."""
    raw = [
        # 0
        [
            "..####..",
            ".##..##.",
            "##....##",
            "##....##",
            "##....##",
            "##....##",
            ".##..##.",
            "..####..",
        ],
        # 1
        [
            "...##...",
            "..###...",
            ".####...",
            "...##...",
            "...##...",
            "...##...",
            "...##...",
            ".######.",
        ],
        # 2
        [
            ".#####..",
            "##...##.",
            ".....##.",
            "....##..",
            "..###...",
            ".##.....",
            "##......",
            "#######.",
        ],
        # 3
        [
            ".#####..",
            "##...##.",
            ".....##.",
            "..####..",
            ".....##.",
            ".....##.",
            "##...##.",
            ".#####..",
        ],
        # 4
        [
            "....##..",
            "...###..",
            "..####..",
            ".##.##..",
            "##..##..",
            "#######.",
            "....##..",
            "....##..",
        ],
        # 5
        [
            "#######.",
            "##......",
            "######..",
            ".....##.",
            ".....##.",
            ".....##.",
            "##...##.",
            ".#####..",
        ],
        # 6
        [
            "..####..",
            ".##.....",
            "##......",
            "######..",
            "##...##.",
            "##...##.",
            "##...##.",
            ".#####..",
        ],
        # 7
        [
            "#######.",
            "##...##.",
            "....##..",
            "...##...",
            "..##....",
            "..##....",
            "..##....",
            "..##....",
        ],
        # 8
        [
            ".#####..",
            "##...##.",
            "##...##.",
            ".#####..",
            "##...##.",
            "##...##.",
            "##...##.",
            ".#####..",
        ],
        # 9
        [
            ".#####..",
            "##...##.",
            "##...##.",
            ".######.",
            ".....##.",
            "....##..",
            "..###...",
            ".###....",
        ],
    ]
    out = np.zeros((10, 8, 8), dtype=np.float64)
    for d, rows in enumerate(raw):
        for r, line in enumerate(rows):
            for c, ch in enumerate(line):
                out[d, r, c] = 1.0 if ch == "#" else 0.0
    return out


def train_digit_mlp(prototypes: np.ndarray):
    """
    Train a compact, quantization-friendly 2-layer MLP (64 -> 16 ReLU -> 10)
    with noisy/shifted augmentations in pure NumPy.
    Returns (test_digits_10x64, w1, b1, w2, b2).
    """
    rng = np.random.default_rng(1337)

    xs = []
    ys = []
    for d in range(10):
        base = prototypes[d]
        for _ in range(80):
            # Mild random sensor noise + subtle 1px shifts on some samples
            sample = base.copy()
            if rng.random() < 0.25:
                shift_r = int(rng.choice([-1, 0, 1]))
                shift_c = int(rng.choice([-1, 0, 1]))
                sample = np.roll(sample, shift=(shift_r, shift_c), axis=(0, 1))
            noisy = np.clip(sample + rng.normal(0.0, 0.14, size=(8, 8)), 0.0, 1.0)
            xs.append(noisy.ravel())
            ys.append(d)

    x_train = np.array(xs, dtype=np.float64)
    y_train = np.array(ys, dtype=np.int64)
    y_onehot = np.eye(10, dtype=np.float64)[y_train]

    # Xavier init
    w1 = rng.normal(0.0, np.sqrt(2.0 / 64.0), size=(64, 16))
    b1 = np.zeros(16, dtype=np.float64)
    w2 = rng.normal(0.0, np.sqrt(2.0 / 16.0), size=(16, 10))
    b2 = np.zeros(10, dtype=np.float64)

    lr = 0.25
    wd = 1e-3
    n = x_train.shape[0]
    for _ in range(550):
        z1 = x_train @ w1 + b1
        h1 = np.maximum(0.0, z1)
        logits = h1 @ w2 + b2
        logits_s = logits - np.max(logits, axis=1, keepdims=True)
        probs = np.exp(logits_s)
        probs /= np.sum(probs, axis=1, keepdims=True)

        dlogits = (probs - y_onehot) / n
        dw2 = h1.T @ dlogits + wd * w2
        db2 = np.sum(dlogits, axis=0)
        dh1 = dlogits @ w2.T
        dz1 = dh1 * (z1 > 0.0)
        dw1 = x_train.T @ dz1 + wd * w1
        db1 = np.sum(dz1, axis=0)

        w1 -= lr * dw1
        b1 -= lr * db1
        w2 -= lr * dw2
        b2 -= lr * db2

    # Generate 10 realistic noisy test digits (unseen random draw)
    test_rng = np.random.default_rng(2026)
    test_x = np.zeros((10, 64), dtype=np.float64)
    for d in range(10):
        noisy = np.clip(prototypes[d] + test_rng.normal(0.0, 0.12, size=(8, 8)), 0.0, 1.0)
        test_x[d] = noisy.ravel()

    return test_x, w1, b1, w2, b2


def main():
    DEMO.mkdir(parents=True, exist_ok=True)
    img = build_sobel_scene()
    protos = build_digit_prototypes()
    test_x, w1, b1, w2, b2 = train_digit_mlp(protos)

    inputs_path = DEMO / "demo_inputs.json"
    inputs_path.write_text(
        json.dumps(
            {
                "sobel": {"image": img.tolist()},
                "mlp": {
                    "digits_x": test_x.tolist(),
                    "w1": w1.tolist(),
                    "b1": b1.tolist(),
                    "w2": w2.tolist(),
                    "b2": b2.tolist(),
                },
            }
        ),
        encoding="utf-8",
    )

    rtl_sources = [
        SRC / "mxfp4_mac.v",
        SRC / "systolic_array.v",
        SRC / "scale_unit.v",
        SRC / "stream_ctrl.v",
        SRC / "project.v",
        TEST / "tb.v",
    ]
    build_dir = TEST / "sim_build" / "demo"
    runner = get_runner("icarus")
    runner.build(
        sources=rtl_sources,
        hdl_toplevel="tb",
        includes=[SRC],
        build_args=["-g2005", "-Wall"],
        timescale=("1ns", "1ps"),
        build_dir=build_dir,
        always=True,
    )
    os.environ["DEMO_WORK_DIR"] = str(DEMO)
    results_xml = build_dir / "results.xml"
    runner.test(
        hdl_toplevel="tb",
        test_module="demo_sim",
        test_dir=DEMO,
        results_xml=str(results_xml),
    )

    tree = ET.parse(results_xml)
    if tree.findall(".//failure") or tree.findall(".//error"):
        raise RuntimeError(f"Demo simulation failed! Check {results_xml}")

    # Remove intermediate inputs file once trace.json & trace_data.js are produced
    inputs_path.unlink(missing_ok=True)
    print(f"Generated {DEMO / 'trace.json'} and {DEMO / 'trace_data.js'} strictly from Verilog RTL!")


if __name__ == "__main__":
    sys.exit(main())
