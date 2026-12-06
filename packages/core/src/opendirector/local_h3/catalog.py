"""Pinned sources for the managed local H3 runtime.

Everything here comes from public projects: ComfyUI (GPL-3.0) as the execution
engine and the Comfy-Org MiniMax H3 redistribution on ModelScope for weights.
The local tier targets an 8-12 GB NVIDIA GPU, so it uses the W6A8 diffusion
model, the NVFP4 text encoder and the INT8 video VAE.
"""
from __future__ import annotations

from dataclasses import dataclass

COMFYUI_VERSION = '0.47.0'
COMFYUI_COMMIT = '8624999ebff41d7977b60bdb40a8726f36f24aab'
COMFYUI_MIRRORS = (
    'https://gitcode.com/gh_mirrors/co/ComfyUI.git',
    'https://gitee.com/mirrors/ComfyUI.git',
    'https://github.com/comfyanonymous/ComfyUI.git',
)

MODELSCOPE_REPO = 'Comfy-Org/minimax-H3'
MODELSCOPE_REVISION = 'master'
MODELSCOPE_ENDPOINT = 'https://modelscope.cn'


@dataclass(frozen=True)
class Artifact:
    path: str
    size: int
    sha256: str

    @property
    def filename(self) -> str:
        return self.path.rsplit('/', 1)[-1]


# Tier "lite": about 36.9 GB of weights, expected to run on 8-12 GB of VRAM
# through ComfyUI dynamic loading. Text-to-video and image-to-video share the
# fl2va diffusion model; reference-to-video needs the ref2va model instead.
LITE_ARTIFACTS = (
    Artifact('diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors',
             15_983_746_636, 'ac746a2e41628ab25afd44d2b22a7fab8d7e66cd07a01bf89ed9d74b0d3f0c35'),
    Artifact('text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors',
             15_687_142_551, '35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6'),
    Artifact('vae/minimax_h3_video_vae_int8_convrot.safetensors',
             2_811_065_184, '52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e'),
    Artifact('vae/minimax_h3_audio_vae_fp32.safetensors',
             605_254_808, '8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48'),
    Artifact('loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors',
             1_956_193_000, '2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e'),
)

REFERENCE_ARTIFACT = Artifact('diffusion_models/minimax_h3_ref2va_pruned_w6a8.safetensors',
                              15_983_746_636, 'ece96bbbce76670ec782de84acc888fd9d9b210bd2ab97c1957b39896734f9f1')

MODEL_NAMES = {
    'diffusion': 'minimax_h3_fl2va_pruned_w6a8.safetensors',
    'reference_diffusion': 'minimax_h3_ref2va_pruned_w6a8.safetensors',
    'text_encoder': 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors',
    'video_vae': 'minimax_h3_video_vae_int8_convrot.safetensors',
    'audio_vae': 'minimax_h3_audio_vae_fp32.safetensors',
    'turbo_lora': 'minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors',
}

# ComfyUI reads these folders through --models-directory.
MODEL_FOLDERS = ('diffusion_models', 'text_encoders', 'vae', 'loras')

# Room for the source tree, the virtual environment, pip caches and outputs on
# top of the weights. Kept conservative; the installer checks the real volume.
EXTRA_BYTES = 12 * 1024 ** 3


def artifact_bytes(artifacts=LITE_ARTIFACTS) -> int:
    return sum(artifact.size for artifact in artifacts)


def install_bytes(artifacts=LITE_ARTIFACTS) -> int:
    return artifact_bytes(artifacts) + EXTRA_BYTES
