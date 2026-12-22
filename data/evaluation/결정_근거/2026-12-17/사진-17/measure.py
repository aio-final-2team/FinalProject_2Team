import json, os, statistics, subprocess, tempfile, time
from pathlib import Path
from unittest.mock import patch
from app.core import growth_videos as video

root = Path("data/fixtures/virtual_photos")
photos = [p["file"] for p in json.loads((root/"manifest.json").read_text())["photos"]
          if p["kind"] in ("solo", "small_group", "group")][:24]
assert len(set(photos)) == 24 and video.PHOTO_SECONDS == 2.5 and video.TRANSITION_SECONDS == .5
os.environ.pop("GROWTH_VIDEO_TEST_SECONDS", None)
checkpoint = Path(__file__).with_name("progress.json")
rows = json.loads(checkpoint.read_text()) if checkpoint.exists() else []
summary = []
settings = [(n,s) for n in (3,6,12,24) for s in (2.5,4)]
with tempfile.TemporaryDirectory(dir=".") as folder:
    out = Path(folder)/"growth.mp4"
    for trial in range(3):
        for n,s in settings[trial*3:]+settings[:trial*3]:
            if any((r["trial"],r["count"],r["seconds"]) == (trial+1,n,s) for r in rows):
                continue
            paths = [root/p for p in photos[:n]]
            load = os.getloadavg()[0]
            with patch.object(video,"PHOTO_SECONDS",s):
                start = time.perf_counter()
                try:
                    video.encode(paths,out)
                    status = "done"
                except subprocess.TimeoutExpired:
                    status = "timeout"
                elapsed = time.perf_counter()-start
            duration = size = None
            if status == "done":
                duration = float(subprocess.check_output(["ffprobe","-v","error","-show_entries",
                    "format=duration","-of","csv=p=0",str(out)]))
                assert abs(duration-(n*s-(n-1)*.5)) < .05
                size = out.stat().st_size
            row = dict(trial=trial+1,count=n,seconds=s,elapsed=elapsed,bytes=size,duration=duration,
                       load1=load,status=status)
            rows.append(row)
            checkpoint.with_suffix(".tmp").write_text(json.dumps(rows,indent=2))
            checkpoint.with_suffix(".tmp").replace(checkpoint)
            print("[TEST]",row,flush=True)
            out.unlink(missing_ok=True)
for n,s in settings:
    batch = [r for r in rows if (r["count"],r["seconds"])==(n,s)]
    assert len(batch) == 3
    done = [r for r in batch if r["status"]=="done"]
    summary.append(dict(count=n,seconds=s,completed=len(done),**{k:statistics.median(r[k] for r in done) if done else None
                      for k in ("elapsed","bytes","duration")}))
Path(__file__).with_name("results.json").write_text(json.dumps(dict(commit="ad2958df",photos=photos,
    ffmpeg=video.imageio_ffmpeg.get_ffmpeg_version(),summary=summary,rows=rows),indent=2)+"\n")
checkpoint.unlink()
