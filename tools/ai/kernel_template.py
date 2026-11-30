# Runs on Kaggle's free GPUs (2x T4). GitHub Actions inserts JOB below and pushes this as a Kaggle script.
# Speed: prompts are encoded once (text encoder then freed), the video model stays on the GPU,
# and clips are split across both GPUs in two worker processes.
JOB = __JOB__
NEG_DEFAULT = ('blurry, low quality, distorted face, deformed hands, extra fingers, text, watermark, logo, subtitles, '
               'cartoon, static image, jpeg artifacts, oversaturated, ugly, bad anatomy, worst quality')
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
    mid = JOB.get('model', 'Wan-AI/Wan2.1-T2V-1.3B-Diffusers')
    snapshot_download(mid)   # download once before workers start
    # encode every prompt ONCE here (the text encoder is ~11 GB; loading it in each worker ran out of RAM)
    from transformers import AutoTokenizer, UMT5EncoderModel
    from diffusers import WanPipeline
    dt0 = {'fp16': torch.float16, 'bf16': torch.bfloat16, 'fp32': torch.float32}[JOB.get('dtype', 'fp16')]
    tp = WanPipeline.from_pretrained(mid, transformer=None, vae=None, torch_dtype=torch.float16)
    tp.text_encoder.to('cuda:0')
    NEG0 = JOB.get('negative', NEG_DEFAULT)
    embs = {}
    with torch.no_grad():
        for c in JOB['clips']:
            pe, ne = tp.encode_prompt(prompt=c['prompt'], negative_prompt=NEG0, do_classifier_free_guidance=True, device='cuda:0')
            embs[c['name']] = (pe.to(dt0).cpu(), ne.to(dt0).cpu())
    torch.save(embs, '/kaggle/working/emb.pt'); del tp; import gc; gc.collect(); torch.cuda.empty_cache()
    log('prompts encoded', len(embs))
    procs = []
    for i in range(n):
        procs.append(subprocess.Popen([sys.executable, __file__], env={**os.environ, 'WORKER': str(i), 'NWORK': str(n), 'CUDA_VISIBLE_DEVICES': str(i)}))
        time.sleep(90)   # stagger model loading so both workers never peak RAM together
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
pipe = WanPipeline.from_pretrained(mid, vae=vae, text_encoder=None, tokenizer=None, torch_dtype=dt)
emb = {k: (a.to('cuda'), b.to('cuda')) for k, (a, b) in torch.load('/kaggle/working/emb.pt').items() if k in {c['name'] for c in mine}}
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
