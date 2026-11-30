# Runs on Kaggle's free GPUs (2x T4). GitHub Actions inserts JOB below and pushes this as a Kaggle script.
# Speed: prompts are encoded once (text encoder then freed), the video model stays on the GPU,
# and clips are split across both GPUs in two worker processes.
JOB = __JOB__
import subprocess, sys, time, json, os
t0 = time.time()
def log(*a): print(f"[{time.time()-t0:7.1f}s]", *a, flush=True)
WORKER = os.environ.get('WORKER')
if WORKER is None:
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-U', 'diffusers>=0.33.0', 'transformers>=4.49', 'accelerate',
                    'ftfy', 'imageio', 'imageio-ffmpeg', 'sentencepiece'], check=True)
    import torch
    n = max(1, min(torch.cuda.device_count(), 2)); log('gpus', n)
    os.makedirs('/kaggle/working/out', exist_ok=True)
    from huggingface_hub import snapshot_download
    snapshot_download(JOB.get('model', 'Wan-AI/Wan2.1-T2V-1.3B-Diffusers'))   # download once before workers start
    procs = [subprocess.Popen([sys.executable, __file__], env={**os.environ, 'WORKER': str(i), 'NWORK': str(n), 'CUDA_VISIBLE_DEVICES': str(i)}) for i in range(n)]
    for p in procs: p.wait()
    rep = []
    for i in range(n):
        f = f'/kaggle/working/out/report_{i}.json'
        if os.path.exists(f): rep += json.load(open(f))
    json.dump(rep, open('/kaggle/working/out/report.json', 'w'), indent=1); log('done', rep)
    sys.exit(0)
import torch, numpy as np
from diffusers import AutoencoderKLWan, WanPipeline
from diffusers.utils import export_to_video
w, nw = int(WORKER), int(os.environ['NWORK'])
mine = [c for k, c in enumerate(JOB['clips']) if k % nw == w]
mid = JOB.get('model', 'Wan-AI/Wan2.1-T2V-1.3B-Diffusers')
dt = {'fp16': torch.float16, 'bf16': torch.bfloat16, 'fp32': torch.float32}[JOB.get('dtype', 'fp16')]
vae = AutoencoderKLWan.from_pretrained(mid, subfolder='vae', torch_dtype=torch.float32)
pipe = WanPipeline.from_pretrained(mid, vae=vae, torch_dtype=dt)
NEG = JOB.get('negative', 'blurry, low quality, distorted face, deformed hands, extra fingers, text, watermark, logo, subtitles, '
                          'cartoon, static image, jpeg artifacts, oversaturated, ugly, bad anatomy, worst quality')
# 1) encode all prompts with the text encoder on GPU, then free it
pipe.text_encoder.to('cuda')
emb = {}
with torch.no_grad():
    for c in mine:
        pe, ne = pipe.encode_prompt(prompt=c['prompt'], negative_prompt=NEG, do_classifier_free_guidance=True, device='cuda')
        emb[c['name']] = (pe.to(dt), ne.to(dt))
pipe.text_encoder.to('cpu'); del pipe.text_encoder; pipe.text_encoder = None
torch.cuda.empty_cache()
pipe.transformer.to('cuda'); pipe.vae.to('cuda')
log(f'worker {w}: model on GPU, {len(mine)} clips')
report = []
for c in mine:
    t = time.time()
    try:
        pe, ne = emb[c['name']]
        g = torch.Generator('cpu').manual_seed(int(c.get('seed', 42)))
        frames = pipe(prompt_embeds=pe, negative_prompt_embeds=ne, height=JOB.get('h', 832), width=JOB.get('w', 480),
                      num_frames=c.get('frames', JOB.get('frames', 49)), guidance_scale=JOB.get('cfg', 5.0),
                      num_inference_steps=JOB.get('steps', 30), generator=g).frames[0]
        arr = np.asarray(frames, dtype=np.float32)
        ok = bool(np.isfinite(arr).all()) and float(arr.std()) > 0.01
        export_to_video(frames, f"/kaggle/working/out/{c['name']}.mp4", fps=JOB.get('fps', 16))
        report.append({'name': c['name'], 'gpu': w, 'secs': round(time.time() - t, 1), 'ok': ok})
    except Exception as e:
        report.append({'name': c['name'], 'gpu': w, 'error': repr(e)[:400]})
    log('clip', report[-1])
    json.dump(report, open(f'/kaggle/working/out/report_{w}.json', 'w'), indent=1)
