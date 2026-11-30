# Runs on Kaggle's free GPU. GitHub Actions inserts JOB (prompts + settings) below and pushes this as a Kaggle script.
JOB = __JOB__
import subprocess, sys, time, json, os
t0 = time.time()
def log(*a):
    print(f"[{time.time()-t0:7.1f}s]", *a, flush=True)
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-U', 'diffusers>=0.33.0', 'transformers>=4.49', 'accelerate',
                'ftfy', 'imageio', 'imageio-ffmpeg', 'sentencepiece'], check=True)
import torch, numpy as np
from diffusers import AutoencoderKLWan, WanPipeline
from diffusers.utils import export_to_video
log('torch', torch.__version__, 'cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '-')
mid = JOB.get('model', 'Wan-AI/Wan2.1-T2V-1.3B-Diffusers')
dt = {'fp16': torch.float16, 'bf16': torch.bfloat16, 'fp32': torch.float32}[JOB.get('dtype', 'fp16')]
vae = AutoencoderKLWan.from_pretrained(mid, subfolder='vae', torch_dtype=torch.float32)
pipe = WanPipeline.from_pretrained(mid, vae=vae, torch_dtype=dt)
pipe.enable_model_cpu_offload()
log('model loaded', mid, JOB.get('dtype', 'fp16'))
NEG = JOB.get('negative', 'blurry, low quality, distorted face, deformed hands, extra fingers, text, watermark, logo, cartoon, '
                          'static, jpeg artifacts, oversaturated, ugly, bad anatomy, worst quality')
os.makedirs('/kaggle/working/out', exist_ok=True)
report = []
for c in JOB['clips']:
    t = time.time()
    try:
        g = torch.Generator('cpu').manual_seed(int(c.get('seed', 42)))
        frames = pipe(prompt=c['prompt'], negative_prompt=NEG, height=JOB.get('h', 832), width=JOB.get('w', 480),
                      num_frames=JOB.get('frames', 49), guidance_scale=JOB.get('cfg', 5.0),
                      num_inference_steps=JOB.get('steps', 30), generator=g).frames[0]
        arr = np.asarray(frames, dtype=np.float32)
        ok = bool(np.isfinite(arr).all()) and float(arr.std()) > 0.01
        export_to_video(frames, f"/kaggle/working/out/{c['name']}.mp4", fps=JOB.get('fps', 16))
        report.append({'name': c['name'], 'secs': round(time.time() - t, 1), 'ok': ok, 'mean': float(arr.mean()), 'std': float(arr.std())})
    except Exception as e:
        report.append({'name': c['name'], 'error': repr(e)[:400]})
    log('clip', report[-1])
    json.dump(report, open('/kaggle/working/out/report.json', 'w'), indent=1)
log('done')
