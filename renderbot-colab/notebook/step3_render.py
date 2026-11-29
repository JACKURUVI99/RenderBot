#@title 3. Render { display-mode: "form" }
#@markdown To pause, press ■ on this cell. Run it again to continue from where it stopped.
import html
import json
import os
import shutil
import subprocess

import ipywidgets as w
from IPython.display import display

if "scene_box" not in globals():
    raise SystemExit("Run step 2 first.")
if end_box.value < start_box.value:
    raise SystemExit("End is before Start.")

FFMPEG = "ffmpeg"
FORMAT = format_box.value
EXT = "png" if FORMAT == "PNG" else "exr"
FRAMES_DIR = f"{JOB_DIR}/frames"
WHERE = (f"My Drive &gt; RenderBot &gt; {html.escape(NAME)}" if JOB_DIR.startswith(MY_DRIVE)
         else "this Colab session only (lost when it ends)")

job = dict(scene=scene_box.value, camera=camera_box.value, engine=engine_box.value.upper(),
           samples=samples_box.value, width=width_box.value, height=height_box.value,
           frame_start=start_box.value, frame_end=end_box.value, fps=fps_box.value,
           format=FORMAT, denoise=denoise_box.value, restart=restart_box.value)
with open(f"{JOB_DIR}/job.json", "w", encoding="utf-8") as handle:
    json.dump(job, handle, indent=1)
restart_box.value = False  # only start over once

if each_box.value or zip_box.value or mp4_box.value:
    from google.colab import files

# ---- progress display ----
status = w.HTML("Starting Blender…")
frame_bar = w.IntProgress(min=0, max=1, description="Frames", bar_style="info", layout=w.Layout(width="100%"))
sample_bar = w.FloatProgress(min=0, max=1, description="Samples", layout=w.Layout(width="100%"))
display(w.VBox([status, frame_bar, sample_bar]))

times, outcome, total, finished = [], None, 0, 0
log_path = f"{WORK_DIR}/render_log.txt"
process = subprocess.Popen(blender("render"), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
try:
    with open(log_path, "w", encoding="utf-8") as log:
        for line in process.stdout:
            log.write(line)
            if not line.startswith("RB "):
                continue
            event = json.loads(line[3:])
            kind = event["type"]
            if kind == "start":
                total, finished = event["total"], event["skipped"]
                frame_bar.max, frame_bar.value = max(total, 1), finished
                status.value = f"{total} frames · {finished} already done"
            elif kind == "sample":
                sample_bar.value = event["sample"] / max(event["of"], 1)
            elif kind == "frame":
                times.append(event["seconds"])
                finished = event["done"]
                frame_bar.value, sample_bar.value = finished, 0
                recent = times[-5:]
                left = (total - finished) * sum(recent) / len(recent)
                status.value = (f"<b>{finished / total:.0%}</b> · frame {event['frame']} took "
                                f"{event['seconds']} s · about {int(left // 60)} min {int(left % 60)} s left")
                if each_box.value:
                    files.download(f"{FRAMES_DIR}/frame_{event['frame']:05d}.{EXT}")
            elif kind == "end":
                outcome = event["state"]
            elif kind == "error":
                outcome = "error: " + event["message"]
    process.wait()
except KeyboardInterrupt:
    outcome = "paused"
finally:
    if process.poll() is None:
        process.kill()
        process.wait()
    shutil.copyfile(log_path, f"{JOB_DIR}/render_log.txt")

if outcome is None:
    outcome = f"error: Blender stopped unexpectedly (code {process.returncode}). See render_log.txt"

if outcome == "done":
    frame_bar.bar_style, sample_bar.value = "success", 1
    status.value = f"<b>Done.</b> Frames are in {WHERE}."
    if mp4_box.value and FORMAT == "PNG":
        status.value += " Making MP4…"
        video = f"{JOB_DIR}/{NAME}.mp4"
        made = subprocess.run([
            FFMPEG, "-y", "-loglevel", "error", "-framerate", str(fps_box.value),
            "-start_number", str(start_box.value), "-i", f"{FRAMES_DIR}/frame_%05d.png",
            "-frames:v", str(end_box.value - start_box.value + 1),
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",  # H.264 needs even sizes
            "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", video,
        ], capture_output=True, text=True)
        if made.returncode:
            status.value = f"<b>Done.</b> Frames are in {WHERE}. MP4 failed: {html.escape(made.stderr[-300:])}"
        else:
            status.value = f"<b>Done.</b> Frames and MP4 are in {WHERE}."
            files.download(video)
    if zip_box.value:
        archive = shutil.make_archive(f"/content/{NAME}_frames", "zip", FRAMES_DIR)
        files.download(archive)
elif outcome == "paused":
    frame_bar.bar_style = "warning"
    status.value = "<b>Paused.</b> Run this cell again to continue."
elif outcome == "stopped":
    status.value = "<b>Stopped.</b> Run this cell again to continue."
else:
    frame_bar.bar_style = "danger"
    message = outcome.replace("Tick RESTART to render again.", "Tick “Start over” in step 2, then run step 3.")
    status.value = "<b>Error.</b> " + html.escape(message)
