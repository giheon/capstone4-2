"""Stage 0, first task: can every model candidate be downloaded and run on this machine (Apple M4, MPS)?

One model per process, so the peak memory of one does not hide in another. For each candidate: download + load time,
time per input on MPS, peak memory, and whether MPS gives the same numbers as the CPU (a wrong MPS kernel would
silently change every similarity measured later).

    uv run python experiments/grouping/scripts/models_check.py --all
    uv run python experiments/grouping/scripts/models_check.py --model dinov2-small   # one candidate, in this process
"""

from __future__ import annotations

import argparse
import json
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
OUT = ROOT / "experiments/grouping/stage0/models"
MIN_FREE_GB = 8.0  # the disk had 15 GB free when this was written: never download below this
BATCH = 16

# key -> (what it is for, packages the project does not have, expected download in MB)
MODELS: dict[str, tuple[str, list[str], int]] = {
    "dinov2-small": ("appearance", [], 88),
    "dinov2-base": ("appearance", [], 346),
    "dinov2-large": ("appearance", [], 1218),
    "dinov3-base": ("appearance", ["timm"], 343),
    "dinov3-large": ("appearance", ["timm"], 1212),
    "siglip2-base": ("appearance", [], 1501),
    "osnet-x1.0": ("appearance (reference)", ["torchreid", "gdown", "tensorboard"], 17),
    "raft-large": ("following", [], 21),
    "raft-small": ("following", [], 4),
    "lightglue-aliked": ("registration", ["lightglue @ git+https://github.com/cvg/LightGlue.git"], 50),
    "lightglue-sift": ("registration", ["lightglue @ git+https://github.com/cvg/LightGlue.git"], 50),
}
HF = {
    "dinov2-small": "facebook/dinov2-small",
    "dinov2-base": "facebook/dinov2-base",
    "dinov2-large": "facebook/dinov2-large",
    "dinov3-base": "timm/vit_base_patch16_dinov3.lvd1689m",
    "dinov3-large": "timm/vit_large_patch16_dinov3.lvd1689m",
    "siglip2-base": "google/siglip2-base-patch16-224",
    "osnet-x1.0": "kaiyangzhou/osnet",
}
OSNET_FILE = "osnet_x1_0_msmt17_combineall_256x128_amsgrad_ep150_stp60_lr0.0015_b64_fb10_softmax_labelsmooth_flip_jitter.pth"


def free_gb() -> float:
    return shutil.disk_usage(ROOT).free / 1e9


def textured(height: int, width: int, seed: int):
    """A smooth random picture: enough structure for flow and keypoints, and nobody's image."""
    import cv2
    import numpy as np

    rng = np.random.default_rng(seed)
    out = np.zeros((height, width, 3), np.float32)
    for scale in (4, 8, 16, 32):
        small = rng.random((height // scale + 2, width // scale + 2, 3), dtype=np.float32)
        out += cv2.resize(small, (width, height), interpolation=cv2.INTER_CUBIC)
    out = (out - out.min()) / (out.max() - out.min())
    return (out * 255).astype(np.uint8)


def embedder(key: str):
    """(model, input size (h, w), mean, std, forward(model, batch) -> one vector per input)."""
    import torch

    if key.startswith("dinov2"):
        from transformers import AutoModel

        model = AutoModel.from_pretrained(HF[key])
        return model, (224, 224), (0.485, 0.456, 0.406), (0.229, 0.224, 0.225), lambda m, x: m(pixel_values=x).pooler_output
    if key.startswith("dinov3"):
        import timm

        model = timm.create_model(f"hf_hub:{HF[key]}", pretrained=True, num_classes=0)
        config = timm.data.resolve_data_config({}, model=model)
        return model, tuple(config["input_size"][1:]), tuple(config["mean"]), tuple(config["std"]), lambda m, x: m(x)
    if key == "siglip2-base":
        from transformers import AutoModel

        model = AutoModel.from_pretrained(HF[key])
        # transformers 5 returns an output object here (older versions returned the pooled tensor itself)
        return model, (224, 224), (0.5, 0.5, 0.5), (0.5, 0.5, 0.5), lambda m, x: getattr(m.get_image_features(pixel_values=x), "pooler_output", None)
    if key == "osnet-x1.0":
        from huggingface_hub import hf_hub_download
        from torchreid.reid.models import build_model  # the PyPI build (0.2.5) nests the library under `reid`

        model = build_model("osnet_x1_0", num_classes=1, pretrained=False)
        state = torch.load(hf_hub_download(HF[key], OSNET_FILE), map_location="cpu")
        state = {k.removeprefix("module."): v for k, v in state.get("state_dict", state).items() if not k.removeprefix("module.").startswith("classifier")}
        missing, unexpected = model.load_state_dict(state, strict=False)
        assert not unexpected and all(k.startswith("classifier") for k in missing), (missing, unexpected)
        return model, (256, 128), (0.485, 0.456, 0.406), (0.229, 0.224, 0.225), lambda m, x: m(x)
    raise KeyError(key)


def check_embedder(key: str) -> dict:
    import numpy as np
    import torch

    start = time.perf_counter()
    model, (h, w), mean, std, forward = embedder(key)
    model.eval()
    loaded = time.perf_counter() - start
    images = np.stack([textured(h, w, seed) for seed in range(BATCH)])
    x = torch.from_numpy(images).permute(0, 3, 1, 2).float() / 255.0
    x = (x - torch.tensor(mean).view(1, 3, 1, 1)) / torch.tensor(std).view(1, 3, 1, 1)
    with torch.inference_mode():
        cpu = forward(model, x)
        cpu = cpu[1] if isinstance(cpu, tuple) else cpu
        model.to("mps")
        xm = x.to("mps")
        forward(model, xm)  # warm-up: MPS compiles its kernels on the first call
        torch.mps.synchronize()
        tick = time.perf_counter()
        for _ in range(3):
            out = forward(model, xm)
        torch.mps.synchronize()
        each = (time.perf_counter() - tick) / (3 * BATCH)
        out = (out[1] if isinstance(out, tuple) else out).float().cpu()
    cpu = cpu.float()
    cosine = torch.nn.functional.cosine_similarity(cpu, out, dim=1)
    unit = torch.nn.functional.normalize(out, dim=1)
    spread = (unit @ unit.T)[~torch.eye(BATCH, dtype=torch.bool)]
    return {
        "load_s": round(loaded, 1), "input": [h, w], "dim": int(out.shape[1]), "ms_per_input_mps": round(each * 1000, 2),
        "mps_matches_cpu_min_cosine": round(float(cosine.min()), 5),
        # different random pictures must not collapse to one vector: a dead model would show 1.0 here
        "different_inputs_mean_cosine": round(float(spread.mean()), 3),
        "mps_driver_gb": round(torch.mps.driver_allocated_memory() / 1e9, 2),
        "params_m": round(sum(p.numel() for p in model.parameters()) / 1e6, 1),
    }


SHIFT = (6, -4)  # (x, y) pixels the second picture is moved by: the answer the flow and the matcher must find


def pair(height: int = 368, width: int = 640):
    import numpy as np

    base = textured(height + 32, width + 32, 7)
    a = base[16 : 16 + height, 16 : 16 + width]
    b = base[16 - SHIFT[1] : 16 - SHIFT[1] + height, 16 - SHIFT[0] : 16 - SHIFT[0] + width]
    return np.ascontiguousarray(a), np.ascontiguousarray(b)


def check_raft(key: str) -> dict:
    import torch
    from torchvision.models.optical_flow import Raft_Large_Weights, Raft_Small_Weights, raft_large, raft_small

    start = time.perf_counter()
    model = (raft_large(weights=Raft_Large_Weights.DEFAULT) if key == "raft-large" else raft_small(weights=Raft_Small_Weights.DEFAULT)).eval()
    loaded = time.perf_counter() - start
    a, b = (torch.from_numpy(i).permute(2, 0, 1).float().div(127.5).sub(1.0)[None] for i in pair())
    result = {"load_s": round(loaded, 1), "input": list(a.shape[2:]), "params_m": round(sum(p.numel() for p in model.parameters()) / 1e6, 1)}
    with torch.inference_mode():
        for device in ("mps", "cpu"):
            try:
                model.to(device)
                x, y = a.to(device), b.to(device)
                model(x, y)
                if device == "mps":
                    torch.mps.synchronize()
                tick = time.perf_counter()
                flow = model(x, y)[-1]
                if device == "mps":
                    torch.mps.synchronize()
                took = time.perf_counter() - tick
                centre = flow[0, :, 64:-64, 64:-64].float().cpu()
                result[device] = {"ms_per_pair": round(took * 1000, 1), "median_flow_xy": [round(float(centre[0].median()), 2), round(float(centre[1].median()), 2)]}
            except Exception as error:  # noqa: BLE001 - an unsupported MPS kernel is a finding, not a crash
                result[device] = {"error": f"{type(error).__name__}: {str(error)[:200]}"}
    result["expected_flow_xy"] = list(SHIFT)
    result["mps_driver_gb"] = round(torch.mps.driver_allocated_memory() / 1e9, 2)
    return result


def check_lightglue(key: str) -> dict:
    import numpy as np
    import torch
    from lightglue import ALIKED, SIFT, LightGlue
    from lightglue.utils import rbd

    name = key.split("-")[1]
    start = time.perf_counter()
    extractor = (ALIKED(max_num_keypoints=1024) if name == "aliked" else SIFT(max_num_keypoints=1024)).eval()
    matcher = LightGlue(features=name).eval()
    loaded = time.perf_counter() - start
    a, b = (torch.from_numpy(i).permute(2, 0, 1).float().div(255.0) for i in pair())
    result = {"load_s": round(loaded, 1), "input": list(a.shape[1:])}
    with torch.inference_mode():
        for device in ("mps", "cpu"):
            try:
                extractor.to(device), matcher.to(device)
                x, y = a.to(device), b.to(device)
                for _ in range(2):  # the second run is the timed one
                    tick = time.perf_counter()
                    fa, fb = extractor.extract(x), extractor.extract(y)
                    found = rbd(matcher({"image0": fa, "image1": fb}))
                    if device == "mps":
                        torch.mps.synchronize()
                    took = time.perf_counter() - tick
                ka, kb = rbd(fa)["keypoints"].cpu().numpy(), rbd(fb)["keypoints"].cpu().numpy()
                index = found["matches"].cpu().numpy()
                moved = kb[index[:, 1]] - ka[index[:, 0]]
                right = np.abs(moved - np.array(SHIFT)).max(axis=1) <= 1.5 if len(moved) else np.array([])
                result[device] = {"ms_per_pair": round(took * 1000, 1), "keypoints": [len(ka), len(kb)], "matches": len(index),
                                  "matches_with_the_true_shift": int(right.sum())}
            except Exception as error:  # noqa: BLE001 - see check_raft
                result[device] = {"error": f"{type(error).__name__}: {str(error)[:200]}"}
    result["expected_shift_xy"] = list(SHIFT)
    result["mps_driver_gb"] = round(torch.mps.driver_allocated_memory() / 1e9, 2)
    return result


def run_one(key: str) -> dict:
    before = free_gb()
    start = time.perf_counter()
    check = check_raft if key.startswith("raft") else check_lightglue if key.startswith("lightglue") else check_embedder
    result = check(key)
    result.update(total_s=round(time.perf_counter() - start, 1), peak_rss_gb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2),
                  disk_used_gb=round(before - free_gb(), 2))
    return result


# What was read about each candidate's terms on 2026-12-07 (sources in ../stage0/models/README.md).
TERMS = {
    "dinov2": "Apache-2.0 (Hugging Face 모델 카드), 접근 승인 없음",
    "dinov3": "DINOv3 License (timm 저장소의 LICENSE.md, Meta 원문과 sha256 동일), 접근 승인 없음",
    "siglip2": "Apache-2.0 (Hugging Face 모델 카드), 접근 승인 없음",
    "osnet": "코드 MIT. 가중치는 MSMT17(연구 전용 데이터)로 학습 → 참고용, 서비스 채택은 별도 결정",
    "raft": "코드 BSD-3 (torchvision). 가중치의 학습 데이터 조건은 미확인(large 기본값은 Sintel·KITTI·HD1K로 미세조정, KITTI는 CC BY-NC-SA 3.0) → 서비스 채택 전 확인 필요",
    "lightglue-aliked": "LightGlue 코드·가중치 Apache-2.0, ALIKED BSD-3-Clause",
    "lightglue-sift": "LightGlue 코드·가중치 Apache-2.0, SIFT는 OpenCV 내장",
}


def report() -> str:
    results = json.loads((OUT / "results.json").read_text())
    lines = ["| 용도 | 후보 | 실행 | 불러오기 | MPS 속도 | MPS = CPU | 최대 메모리 (RSS / MPS) | 가중치 크기 | 이용 조건 |", "|---|---|---|---|---|---|---|---|---|"]
    for key, row in results.items():
        terms = next(text for prefix, text in TERMS.items() if key.startswith(prefix))
        if "error" in row or "skipped" in row:
            lines.append(f"| {row['purpose']} | {key} | **실패** | – | – | – | – | – | {terms} |")
            continue
        if "ms_per_input_mps" in row:
            speed, same = f"{row['ms_per_input_mps']} ms/장 ({row['input'][0]}×{row['input'][1]}, {row['dim']}차원)", f"코사인 최소 {row['mps_matches_cpu_min_cosine']}"
        else:
            unit = row["mps"]
            speed = f"{unit['ms_per_pair']} ms/쌍 ({row['input'][0]}×{row['input'][1]}, CPU {row['cpu']['ms_per_pair']})"
            same = (f"이동 {unit['median_flow_xy']} (정답 {row['expected_flow_xy']})" if "median_flow_xy" in unit
                    else f"일치점 {unit['matches_with_the_true_shift']}/{unit['matches']}이 정답 이동, CPU와 동일" if unit == {**row["cpu"], "ms_per_pair": unit["ms_per_pair"]}
                    else f"일치점 {unit['matches_with_the_true_shift']}/{unit['matches']} (CPU {row['cpu']['matches_with_the_true_shift']}/{row['cpu']['matches']})")
        lines.append(f"| {row['purpose']} | {key} | 됨 | {row['load_s']} s | {speed} | {same} | {row['peak_rss_gb']} / {row['mps_driver_gb']} GB | "
                     f"{MODELS[key][2]} MB | {terms} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--model", choices=MODELS)
    cli.add_argument("--all", action="store_true")
    cli.add_argument("--only", nargs="+", choices=MODELS, help="with --all: just these")
    cli.add_argument("--report", action="store_true", help="print the table of results.json")
    args = cli.parse_args()
    if args.report:
        print(report())
        return
    if args.model:
        print("RESULT " + json.dumps(run_one(args.model), ensure_ascii=False))
        return
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "results.json"
    results = json.loads(path.read_text()) if path.exists() else {}
    for key in args.only or MODELS:
        purpose, extra, size_mb = MODELS[key]
        if key in results and "error" not in results[key] and "skipped" not in results[key]:
            continue
        if free_gb() - size_mb / 1000 < MIN_FREE_GB:
            results[key] = {"purpose": purpose, "skipped": f"디스크 여유 {free_gb():.1f}GB: 받으면 {MIN_FREE_GB}GB 아래로 내려간다"}
        else:
            command = ["uv", "run", *(part for package in extra for part in ("--with", package)), "python", __file__, "--model", key]
            done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=3600)
            line = next((row for row in done.stdout.splitlines() if row.startswith("RESULT ")), None)
            results[key] = {"purpose": purpose, "extra_packages": extra, **(json.loads(line[7:]) if line else {"error": (done.stderr or done.stdout)[-1500:]})}
        results[key]["free_disk_gb_after"] = round(free_gb(), 1)
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
        print(key, json.dumps(results[key], ensure_ascii=False)[:400], flush=True)


if __name__ == "__main__":
    sys.exit(main())
