# insta-reels
Automated Instagram reels for business owners in the USA, Canada and Australia.

- `tools/daily/` — reel pipeline (voice, music, render) and `PLAYBOOK.md` with the rules the daily task follows.
- `tools/daily/log.md` — every reel posted or scheduled.
- `videos/` — finished reels; Metricool posts them from their raw GitHub URL.
- `.github/workflows/fetch-clips.yml` — downloads stock clips from Pixabay (secret `PIXABAY_API_KEY`) to throwaway `clips-<slug>` branches.
