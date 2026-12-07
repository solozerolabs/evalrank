"""InfiniteTalk (Apache-2.0, MeiGen-AI) on Modal serverless: the talking-avatar board's GPU spike.

One still + one recorded line -> one lip-synced clip, on a rented GPU instead of a fal endpoint,
so the board can price it beside the fal candidates. Config is the cheap production one: 480p,
the lightx2v step-distill LoRA, 4 steps (the repo's own fast recipe).

    modal run infinitetalk_modal.py::download          # once: ~92 GB of weights into a Volume
    modal run infinitetalk_modal.py::spike --clips DIR  # every board still x line -> DIR/*.mp4 + timings.json

``timings.json`` holds per container the cold start (container up -> pipeline loaded) and per
clip the wall seconds of generation, which ``harness.py gpu-row`` turns into $/reel.
"""


import json
import time
from pathlib import Path

import modal

REPO_SHA = "50aa0a94184315407a991ae804d9b58d6d311ba8"
GPU = "H100"
W = Path("/weights")
LORA = "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank32.safetensors"
STEPS, TEXT_CFG, AUDIO_CFG, SHIFT = 4, 1.0, 2.0, 2

weights = modal.Volume.from_name("infinitetalk-weights", create_if_missing=True)
image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "ffmpeg", "libgl1", "libglib2.0-0")
    .pip_install("torch==2.4.1", "torchvision==0.19.1", "torchaudio==2.4.1", "xformers==0.0.28", index_url="https://download.pytorch.org/whl/cu121")
    .pip_install(
        "https://github.com/Dao-AILab/flash-attention/releases/download/v2.7.4.post1/flash_attn-2.7.4.post1+cu12torch2.4cxx11abiFALSE-cp311-cp311-linux_x86_64.whl",
        "opencv-python-headless>=4.9.0.80", "diffusers==0.34.0", "transformers>=4.49.0,<4.52", "tokenizers>=0.20.3", "accelerate==1.1.1",
        "tqdm", "imageio", "easydict", "ftfy", "dashscope", "imageio-ffmpeg", "scikit-image", "loguru", "numpy>=1.23.5,<2",
        "xfuser==0.4.1", "pyloudnorm", "optimum-quanto==0.2.6", "scenedetect", "moviepy==1.0.3", "decord", "librosa", "soundfile",
        "misaki[en]", "kokoro", "einops", "huggingface_hub[hf_transfer]",
        # pin torch here too: flash-attn and xfuser would otherwise pull the latest torch over 2.4.1
        "torch==2.4.1", "torchvision==0.19.1", "torchaudio==2.4.1", "xformers==0.0.28",
        extra_index_url="https://download.pytorch.org/whl/cu121",
    )
    .run_commands(f"git clone https://github.com/MeiGen-AI/InfiniteTalk.git /it && cd /it && git checkout {REPO_SHA}"
                  # ponytail: an unused import that Python 3.11 removed (Modal 1.7 needs 3.11+)
                  " && sed -i '/^from inspect import ArgSpec$/d' wan/multitalk.py")
    .env({"HF_HUB_ENABLE_HF_TRANSFER": "1", "PYTHONPATH": "/it"})
)
app = modal.App("evalrank-infinitetalk-spike", image=image)


@app.function(volumes={W: weights}, timeout=3 * 3600, cpu=8, memory=16384)
def download() -> None:
    from huggingface_hub import hf_hub_download, snapshot_download

    snapshot_download("Wan-AI/Wan2.1-I2V-14B-480P", local_dir=W / "Wan2.1-I2V-14B-480P")
    snapshot_download("TencentGameMate/chinese-wav2vec2-base", local_dir=W / "chinese-wav2vec2-base")
    hf_hub_download("TencentGameMate/chinese-wav2vec2-base", "model.safetensors", revision="refs/pr/1", local_dir=W / "chinese-wav2vec2-base")
    hf_hub_download("MeiGen-AI/InfiniteTalk", "single/infinitetalk.safetensors", local_dir=W / "InfiniteTalk")
    hf_hub_download("Kijai/WanVideo_comfy", LORA, local_dir=W)
    weights.commit()


@app.cls(gpu=GPU, volumes={W: weights}, timeout=3600, scaledown_window=60)
class InfiniteTalk:
    size: str = modal.parameter(default="infinitetalk-480")  # or infinitetalk-720 (same 480P base, the repo's own recipe)

    @modal.enter()
    def load(self) -> None:
        import os
        import sys

        self.container_up = time.time()
        os.chdir("/it")
        sys.argv = [
            "generate_infinitetalk.py", "--ckpt_dir", str(W / "Wan2.1-I2V-14B-480P"), "--wav2vec_dir", str(W / "chinese-wav2vec2-base"),
            "--infinitetalk_dir", str(W / "InfiniteTalk/single/infinitetalk.safetensors"), "--lora_dir", str(W / LORA), "--lora_scale", "1.0",
            "--size", self.size, "--sample_steps", str(STEPS), "--sample_text_guide_scale", str(TEXT_CFG),
            "--sample_audio_guide_scale", str(AUDIO_CFG), "--sample_shift", str(SHIFT), "--mode", "streaming", "--motion_frame", "9",
            "--offload_model", "False", "--input_json", "unused.json",
        ]
        import generate_infinitetalk as g
        import wan

        self.g = g
        self.args = g._parse_args()
        a = self.args
        self.pipe = wan.InfiniteTalkPipeline(
            config=g.WAN_CONFIGS[a.task], checkpoint_dir=a.ckpt_dir, quant_dir=a.quant_dir, device_id=0, rank=0,
            t5_fsdp=False, dit_fsdp=False, use_usp=False, t5_cpu=a.t5_cpu, lora_dir=a.lora_dir, lora_scales=a.lora_scale,
            quant=a.quant, dit_path=a.dit_path, infinitetalk_dir=a.infinitetalk_dir,
        )
        self.fe, self.enc = g.custom_init("cpu", a.wav2vec_dir)
        self.cold_start_s = round(time.time() - self.container_up, 1)

    @modal.method()
    def run(self, still: bytes, still_suffix: str, audio: bytes, prompt: str) -> dict:
        import tempfile

        import soundfile as sf
        import torch

        g, a = self.g, self.args
        started = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / f"still{still_suffix}").write_bytes(still)
            (t / "line.mp3").write_bytes(audio)
            speech = g.audio_prepare_single(str(t / "line.mp3"))
            emb = g.get_embedding(speech, self.fe, self.enc)
            torch.save(emb, t / "1.pt")
            sf.write(t / "sum.wav", speech, 16000)
            clip = {"prompt": prompt, "cond_video": str(t / f"still{still_suffix}"), "cond_audio": {"person1": str(t / "1.pt")}, "video_audio": str(t / "sum.wav")}
            video = self.pipe.generate_infinitetalk(
                clip, size_buckget=a.size, motion_frame=a.motion_frame, frame_num=a.frame_num, shift=a.sample_shift,
                sampling_steps=a.sample_steps, text_guide_scale=a.sample_text_guide_scale, audio_guide_scale=a.sample_audio_guide_scale,
                seed=a.base_seed, offload_model=False, max_frames_num=a.max_frame_num, color_correction_strength=a.color_correction_strength,
                extra_args=a,
            )
            g.save_video_ffmpeg(video, str(t / "out"), [str(t / "sum.wav")], high_quality_save=False)
            mp4 = (t / "out.mp4").read_bytes()
        return {"mp4": mp4, "wall_s": round(time.time() - started, 1), "cold_start_s": self.cold_start_s, "container_up": self.container_up}


@app.local_entrypoint()
def spike(clips: str, items: str = "items-photoreal.json", prompt: str = "", size: str = "infinitetalk-480", only: str = "") -> None:
    """Every still x line of the board's item set, serially on one container (one cold start)."""
    here = Path(__file__).resolve().parents[1]
    spec = json.loads((here / items).read_text())
    stills_dir = (here / items).parent / spec.get("stills_dir", "../stylised-clip")
    out = Path(clips)
    out.mkdir(parents=True, exist_ok=True)
    model = InfiniteTalk(size=size)
    label = f"modal__infinitetalk-{size.rsplit('-', 1)[-1]}p-lightx2v"  # the board row's endpoint, / as __
    rows = []
    t0 = time.time()
    for still in [s for s in spec["stills"] if not only or s["id"] in only.split(",")]:  # --only: just the stills added since
        for line in spec["lines"]:
            got = model.run.remote((stills_dir / still["file"]).read_bytes(), Path(still["file"]).suffix, (here / line["file"]).read_bytes(), prompt)
            name = f"{label}__{still['id']}__{line['id']}.mp4"
            (out / name).write_bytes(got.pop("mp4"))
            rows.append({"still_id": still["id"], "line_id": line["id"], "line_seconds": line["seconds"], **got, "returned_at": time.time()})
            print(name, got)
    (out / "timings.json").write_text(json.dumps({"gpu": GPU, "size": size, "steps": STEPS, "lora": LORA, "repo_sha": REPO_SHA, "invoked_at": t0, "clips": rows}, indent=2))


@app.function(gpu="T4")
def check_imports() -> None:
    """Cheap-GPU smoke test of the pinned stack before a GPU minute is spent."""
    import os
    import sys

    os.chdir("/it")
    sys.argv = ["x"]
    import generate_infinitetalk  # noqa: F401
    import torch

    print("imports ok", torch.__version__)
