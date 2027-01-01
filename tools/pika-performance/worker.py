"""Run the locally installed, qualified Pika eight-step frozen-audio path."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
from time import perf_counter


def sample_video(runtime, torch, conditioning, locked, geometry, *, seed, device):
    model = runtime['build_transformer'](str(runtime['BASE']), subfolder='transformer_ref').to(device)
    runtime['merge_turbo'](model)
    wrapper = runtime['H3DiffusionWrapper'](model.requires_grad_(False).eval()).eval().to(device)
    conditioning = runtime['prepare_conditioning'](conditioning, device, policy='fp32_conditioning_v1')
    locked = locked.to(device)
    before = locked.clone()
    with torch.inference_mode(), runtime['evaluation_noise_scope'](seed, device):
        rng = torch.Generator(device).manual_seed(seed)
        video = torch.randn((1, geometry.num_latent_frames, runtime['G'].VIDEO_LATENT_CHANNELS,
                             geometry.latent_height, geometry.latent_width), generator=rng, device=device)
        sigmas = runtime['inference_sigmas'](8, 12).to(device)
        if len(sigmas) != 9:
            raise ValueError('The qualified eight-step schedule must contain nine sigma values')
        for step, sigma in enumerate(sigmas[:-1]):
            predicted, fixed = wrapper(noisy_image_or_video=video, conditional_dict=conditioning,
                timestep=sigma.expand(1, video.shape[1]).contiguous(), frozen_audio_latents=locked)
            if not torch.equal(fixed, before) or not torch.equal(locked, before):
                raise ValueError('Frozen dialogue changed during sampling')
            video = torch.lerp(video, predicted.float(), 1 - sigmas[step + 1] / sigma)
            print(f'Frozen dialogue: video sampling {step + 1}/8', flush=True)
        latents = video[0].cpu()
    return latents


def run(entry, video, audio, output, prompt, seed, num_frames=None):
    import numpy as np
    import torch
    import subprocess

    started = perf_counter()
    torch.cuda.reset_peak_memory_stats()
    runtime = runpy.run_path(str(entry))
    runtime['configure_numerics_backend']('fp32_conditioning_v1', runtime='inference')
    geometry_rules = runtime['G']

    probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=duration,nb_frames,avg_frame_rate', '-show_entries', 'format=duration',
        '-of', 'json', str(video)], text=True))
    seconds = float(probe['streams'][0].get('duration') or probe['format']['duration'])
    source_frames = round(seconds * geometry_rules.FPS)
    frames = min({geometry_rules.align_num_frames(source_frames),
                  geometry_rules.align_num_frames(max(1, source_frames - 1))},
                 key=lambda count: abs(count / geometry_rules.FPS - seconds))
    target_seconds = frames / geometry_rules.FPS
    if geometry_rules.FPS != 24 or frames % 17 != 5 or num_frames is not None and frames != num_frames:
        raise ValueError('Runtime frame geometry differs from the accepted Pika request')
    if not 4 <= seconds <= 15 or abs(target_seconds - seconds) > .05:
        raise ValueError('Source must already match the H3 frame grid within 50ms; align the shot explicitly')
    wave = runtime['Reference'].from_spec('audio:' + str(audio)).audio
    if wave is None or abs(wave.shape[-1] / geometry_rules.AUDIO_SAMPLE_RATE - seconds) > .05:
        raise ValueError('Approved dialogue must match the shot duration within 50ms')
    reference = runtime['Reference'].from_spec('video:' + str(video))
    reference.audio = None
    request = runtime['Request'](task='ref2va', prompt=prompt, first_image=None, last_image=None,
        references=[reference], height=480, width=832, num_frames=frames,
        reference_rule='tiered', keyframe_fit='crop')
    encoder = runtime['H3ConditionEncoder'](str(runtime['BASE']), device='cuda')
    print('Encoding source shot and approved dialogue', flush=True)
    with runtime['evaluation_noise_scope'](seed, 'cuda'):
        conditioning = encoder.encode(request)
    samples = round(target_seconds * geometry_rules.AUDIO_SAMPLE_RATE)
    original_wave = wave.copy()
    original_samples = wave.shape[-1]
    wave = wave[:, :samples]
    if wave.shape[-1] < samples:
        wave = np.pad(wave, ((0, 0), (0, samples - wave.shape[-1])))
    locked = encoder.encode_audio_latent(wave)
    geometry = conditioning['geometry']
    if locked.shape[1] < geometry.num_audio_latents:
        raise ValueError('Encoded dialogue has insufficient audio latents')
    locked = locked[:, :geometry.num_audio_latents].contiguous()
    encoder.free()
    del encoder
    runtime['clear']()
    latents = sample_video(runtime, torch, conditioning, locked, geometry, seed=seed, device='cuda')
    del conditioning, locked
    runtime['clear']()
    decoders = runtime['H3Decoders'](str(runtime['BASE']), device='cuda')
    with torch.inference_mode():
        pixels = decoders.decode_video(latents)
    if tuple(pixels.shape[:3]) != (frames, 480, 832):
        raise ValueError('Decoded video geometry differs from the accepted request')
    runtime['write_mp4'](str(output), pixels, audio=original_wave)
    report = {'steps': 8, 'frames': frames, 'frozenAudioVerified': True,
        'output': str(output), 'prompt': prompt, 'elapsedSeconds': perf_counter() - started,
        'peakAllocatedGiB': torch.cuda.max_memory_allocated() / 1024 ** 3,
        'peakReservedGiB': torch.cuda.max_memory_reserved() / 1024 ** 3,
        'audioOutput': 'original_waveform', 'audioGridAdjustmentSamples': samples - original_samples,
        'personControl': 'prompt_and_video_reference_only', 'seed': seed,
        'sourceVideoSha256': hashlib.sha256(video.read_bytes()).hexdigest(),
        'sourceAudioSha256': hashlib.sha256(audio.read_bytes()).hexdigest()}
    output.with_suffix('.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('entry', 'video', 'audio', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    prompt = parser.add_mutually_exclusive_group(required=True)
    prompt.add_argument('--prompt')
    prompt.add_argument('--prompt-file', type=Path)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--num-frames', type=int)
    args = parser.parse_args()
    text = args.prompt_file.read_text(encoding="utf-8") if args.prompt_file else args.prompt
    run(args.entry, args.video, args.audio, args.output, text, args.seed, args.num_frames)


if __name__ == '__main__':
    main()
