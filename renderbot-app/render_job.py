"""RenderBot Phase 2: everything that runs inside Blender.

  blender -b             --python render_job.py -- make-test --job DIR
  blender -b scene.blend --python render_job.py -- inspect   --job DIR
  blender -b scene.blend --python render_job.py -- render    --job DIR --work DIR

A job folder holds scene.blend, scene_info.json, job.json, progress.json and frames/.
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import time
import traceback

import bpy
from mathutils import Vector

ENGINES = {
    "CYCLES": ["CYCLES"],
    "EEVEE": ["BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"],
    "WORKBENCH": ["BLENDER_WORKBENCH"],
}
SOFTWARE = ("llvmpipe", "softpipe", "swiftshader", "software")
# Changing any of these makes already rendered frames outdated
LOOK_KEYS = ("scene", "camera", "engine", "samples", "width", "height", "format", "denoise")


def say(**event):
    """One line the notebook can read."""
    print("RB", json.dumps(event), flush=True)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=1)


def md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def make_test(job_dir):
    """Save a 24 frame turntable so the pipeline can be tested without a user file."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    def material(name, color):
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        node = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        node.inputs["Base Color"].default_value = color
        mat.diffuse_color = color
        return mat

    def add(name, data):
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        return obj

    bpy.ops.mesh.primitive_plane_add(size=12)
    bpy.context.object.data.materials.append(material("Floor", (0.5, 0.5, 0.5, 1)))
    bpy.ops.mesh.primitive_monkey_add(size=2.4, location=(0, 0, 1.3))
    monkey = bpy.context.object
    monkey.data.materials.append(material("Red", (0.6, 0.01, 0.03, 1)))
    for frame in range(1, 25):
        monkey.rotation_euler.z = math.tau * (frame - 1) / 24
        monkey.keyframe_insert("rotation_euler", frame=frame)

    light = add("Sun", bpy.data.lights.new("Sun", "SUN"))
    light.data.energy = 3
    light.rotation_euler = (0.7, 0.3, 0)
    camera = add("Camera", bpy.data.cameras.new("Camera"))
    camera.location = (4, -6, 3.5)
    camera.rotation_euler = (Vector((0, 0, 1)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    scene.world = bpy.data.worlds.new("World")
    scene.world.color = (0.05, 0.05, 0.06)

    scene.frame_start, scene.frame_end = 1, 24
    scene.render.resolution_x, scene.render.resolution_y = 640, 360
    scene.render.fps = 24
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(os.path.join(job_dir, "scene.blend")))


def missing_files():
    """External files the .blend points to that are not on this machine."""
    missing = []
    for items in (bpy.data.images, bpy.data.libraries, bpy.data.sounds,
                  bpy.data.movieclips, bpy.data.cache_files, bpy.data.fonts):
        for item in items:
            path = getattr(item, "filepath", "")
            if not path or path.startswith("<") or getattr(item, "packed_file", None):
                continue
            if getattr(item, "source", "") in ("GENERATED", "VIEWER") or "<UDIM>" in path:
                continue
            if not os.path.exists(bpy.path.abspath(path, library=getattr(item, "library", None))):
                missing.append(path)
    return sorted(set(missing))


def inspect(job_dir):
    scenes = []
    for scene in bpy.data.scenes:
        render = scene.render
        scale = render.resolution_percentage / 100
        scenes.append({
            "name": scene.name,
            "cameras": sorted(o.name for o in scene.objects if o.type == "CAMERA"),
            "camera": scene.camera.name if scene.camera else None,
            "engine": render.engine,
            "width": int(render.resolution_x * scale),
            "height": int(render.resolution_y * scale),
            "fps": round(render.fps / render.fps_base, 3),
            "frame_start": scene.frame_start,
            "frame_end": scene.frame_end,
        })
    info = {"blender": bpy.app.version_string, "active_scene": bpy.context.scene.name,
            "scenes": scenes, "missing_files": missing_files()}
    write_json(os.path.join(job_dir, "scene_info.json"), info)


def prepare(job):
    """Apply the job settings to the scene and return it."""
    scene = bpy.data.scenes.get(job["scene"]) if job["scene"] else bpy.context.scene
    if scene is None:
        raise RuntimeError(f"No scene named '{job['scene']}'")
    if job["camera"]:
        camera = scene.objects.get(job["camera"])
        if camera is None or camera.type != "CAMERA":
            raise RuntimeError(f"No camera named '{job['camera']}' in scene '{scene.name}'")
        for marker in scene.timeline_markers:  # markers would switch back to their own cameras
            marker.camera = None
        scene.camera = camera
    if scene.camera is None:
        raise RuntimeError(f"Scene '{scene.name}' has no camera")

    render = scene.render
    for identifier in ENGINES[job["engine"]]:
        try:
            render.engine = identifier
            break
        except TypeError:
            continue
    else:
        raise RuntimeError(f"{job['engine']} is not available")

    # 0 means: keep the value saved in the file
    if job["width"] or job["height"]:
        scale = render.resolution_percentage / 100
        render.resolution_x = job["width"] or int(render.resolution_x * scale)
        render.resolution_y = job["height"] or int(render.resolution_y * scale)
        render.resolution_percentage = 100

    samples = job["samples"]
    if job["engine"] == "CYCLES":
        if samples:
            scene.cycles.samples = samples
        if job["denoise"]:
            scene.cycles.use_denoising = True
        enable_cycles_gpu(scene)
    elif job["engine"] == "EEVEE":
        if samples:
            scene.eevee.taa_render_samples = samples
    elif samples:
        level = max([n for n in (5, 8, 11, 16, 32) if n <= samples], default=None)
        scene.display.render_aa = str(level) if level else "OFF"

    render.use_persistent_data = True  # reuse scene data between frames
    render.use_file_extension = True
    settings = render.image_settings
    if hasattr(settings, "media_type"):
        settings.media_type = "IMAGE"
    settings.file_format = {"PNG": "PNG", "EXR": "OPEN_EXR"}[job["format"]]
    return scene


def enable_cycles_gpu(scene):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = backend
        except TypeError:
            continue
        prefs.refresh_devices()
        if any(d.type == backend for d in prefs.devices):
            for device in prefs.devices:
                device.use = device.type == backend
            scene.cycles.device = "GPU"
            return
    raise RuntimeError("Cycles found no usable GPU")


def check_graphics_gpu():
    import gpu
    name = gpu.platform.renderer_get()
    if any(word in name.lower() for word in SOFTWARE):
        raise RuntimeError(f"Rendering on the CPU ({name}). Run the graphics library cell again.")


def render_job(job_dir, work_dir):
    job = read_json(os.path.join(job_dir, "job.json"))
    if job is None:
        raise RuntimeError("job.json is missing or unreadable")
    first, last = job["frame_start"], job["frame_end"]

    frames_dir = os.path.join(job_dir, "frames")
    os.makedirs(frames_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    progress_path = os.path.join(job_dir, "progress.json")
    stop_path = os.path.join(job_dir, "STOP")
    if os.path.exists(stop_path):
        os.remove(stop_path)

    scene = None
    previous = read_json(progress_path) or {}
    progress = {"state": "starting", "frames": {}, "current": None, "sample": None, "error": None}

    def save():
        progress["updated"] = time.time()
        write_json(progress_path, progress)

    try:
        scene = prepare(job)
        first = first if first >= 0 else scene.frame_start
        last = last if last >= 0 else scene.frame_end
        if last < first:
            raise RuntimeError("The end frame is before the start frame")

        look = {key: job[key] for key in LOOK_KEYS}
        look["blend"] = md5(bpy.data.filepath)
        fingerprint = hashlib.md5(json.dumps(look, sort_keys=True).encode()).hexdigest()
        done = previous.get("frames", {})
        if done and previous.get("fingerprint") != fingerprint and not job.get("restart"):
            # Leave the earlier progress file untouched
            say(type="error", message="The file or settings changed since the last run. Tick RESTART to render again.")
            sys.exit(1)
        if job.get("restart"):
            done = {}

        # A frame counts as finished only if its file is still there with the recorded size
        for number, record in done.items():
            path = os.path.join(frames_dir, record["file"])
            if os.path.exists(path) and os.path.getsize(path) == record["size"]:
                progress["frames"][number] = record

        total = last - first + 1
        todo = [n for n in range(first, last + 1) if str(n) not in progress["frames"]]
        progress.update(fingerprint=fingerprint, state="rendering", frame_start=first, frame_end=last,
                        total=total, fps=job["fps"] or round(scene.render.fps / scene.render.fps_base, 3))
        save()
        say(type="start", total=total, skipped=total - len(todo))

        last_write, last_say = [0.0], [0.0]

        def on_stats(*args):
            match = re.search(r"(?:Sample|Rendering)\s+(\d+)\s*/\s*(\d+)", " ".join(map(str, args)))
            if not match:
                return
            now = time.time()
            if now - last_say[0] > 0.5:
                last_say[0] = now
                say(type="sample", sample=int(match[1]), of=int(match[2]))
            # Write at most every few seconds, to stay within Drive limits
            if now - last_write[0] > 3:
                last_write[0] = now
                progress["sample"] = [int(match[1]), int(match[2])]
                save()

        bpy.app.handlers.render_stats.append(on_stats)

        for index, number in enumerate(todo):
            if os.path.exists(stop_path):
                progress["state"] = "stopped"
                break
            progress.update(current=number, sample=None)
            save()
            started = time.time()
            scene.frame_set(number)
            scene.render.filepath = os.path.join(os.path.abspath(work_dir), f"frame_{number:05d}")
            local = scene.render.filepath + (".png" if job["format"] == "PNG" else ".exr")
            if os.path.exists(local):
                os.remove(local)
            bpy.ops.render.render(write_still=True, scene=scene.name)
            if not os.path.exists(local):
                raise RuntimeError(f"Frame {number} wrote no image")
            if index == 0 and job["engine"] != "CYCLES":
                check_graphics_gpu()

            name = os.path.basename(local)
            record = {"file": name, "size": os.path.getsize(local), "md5": md5(local),
                      "seconds": round(time.time() - started, 2)}
            shutil.copyfile(local, os.path.join(frames_dir, name))
            os.remove(local)
            progress["frames"][str(number)] = record
            save()
            say(type="frame", frame=number, seconds=record["seconds"],
                done=sum(first <= int(n) <= last for n in progress["frames"]), total=total)
        else:
            progress["state"] = "done"

        progress.update(current=None, sample=None)
        save()
        say(type="end", state=progress["state"])
    except Exception as error:
        traceback.print_exc()
        if scene is not None and "fingerprint" in progress:
            progress.update(state="error", error=str(error))
            save()
        elif not previous.get("frames"):
            progress.update(state="error", error=str(error))
            save()
        say(type="error", message=str(error))
        sys.exit(1)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("make-test", "inspect", "render"))
    parser.add_argument("--job", required=True)
    parser.add_argument("--work")
    args = parser.parse_args(argv)
    if args.command == "make-test":
        make_test(args.job)
    elif args.command == "inspect":
        inspect(args.job)
    else:
        render_job(args.job, args.work)


main()
