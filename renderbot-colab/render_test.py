"""RenderBot Phase 1: render one frame with one engine and report what happened.

Run by Blender:
  blender -b [file.blend] --python render_test.py -- --engine CYCLES --out DIR
"""
import argparse
import json
import os
import sys
import time
import traceback

import bpy
from mathutils import Vector

ENGINES = {
    "CYCLES": ["CYCLES"],
    # The EEVEE identifier differs between Blender versions
    "EEVEE": ["BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"],
    "WORKBENCH": ["BLENDER_WORKBENCH"],
}


def build_test_scene():
    """A small lit scene, used when no .blend file is given."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    def material(name, color):
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        node = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        node.inputs["Base Color"].default_value = color
        mat.diffuse_color = color  # used by Workbench
        return mat

    bpy.ops.mesh.primitive_plane_add(size=12)
    bpy.context.object.data.materials.append(material("Floor", (0.5, 0.5, 0.5, 1)))
    bpy.ops.mesh.primitive_monkey_add(size=2.4, location=(0, 0, 1.3))
    bpy.context.object.data.materials.append(material("Red", (0.6, 0.01, 0.03, 1)))

    light = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    light.data.energy = 3
    light.rotation_euler = (0.7, 0.3, 0)
    scene.collection.objects.link(light)

    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    camera.location = (4, -6, 3.5)
    camera.rotation_euler = (Vector((0, 0, 1)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(camera)
    scene.camera = camera

    world = bpy.data.worlds.new("World")
    world.color = (0.05, 0.05, 0.06)
    scene.world = world


def set_engine(scene, engine):
    for identifier in ENGINES[engine]:
        try:
            scene.render.engine = identifier
            return identifier
        except TypeError:
            continue
    raise RuntimeError(f"{engine} is not available in this Blender build")


def enable_cycles_gpu(scene):
    """Turn on the first working GPU backend. Fails instead of silently using the CPU."""
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = backend
        except TypeError:
            continue
        prefs.refresh_devices()
        gpus = [d for d in prefs.devices if d.type == backend]
        if gpus:
            for device in prefs.devices:
                device.use = device.type == backend
            scene.cycles.device = "GPU"
            return f"{backend}: " + ", ".join(d.name for d in gpus)
    raise RuntimeError("Cycles found no usable GPU")


def set_samples(scene, engine, samples):
    """Apply the sample count and return the value actually used."""
    if engine == "CYCLES":
        scene.cycles.samples = samples
        return scene.cycles.samples
    if engine == "EEVEE":
        scene.eevee.taa_render_samples = samples
        return scene.eevee.taa_render_samples
    # Workbench only offers fixed anti-aliasing levels
    levels = [5, 8, 11, 16, 32]
    level = max([n for n in levels if n <= samples], default=None)
    scene.display.render_aa = str(level) if level else "OFF"
    return level or 1


def is_blank(path):
    """True when every sampled pixel has the same colour."""
    image = bpy.data.images.load(path)
    pixels = list(image.pixels)
    step = image.channels * max(1, len(pixels) // image.channels // 5000)
    colors = {tuple(round(v, 3) for v in pixels[i:i + 3]) for i in range(0, len(pixels), step)}
    bpy.data.images.remove(image)
    return len(colors) < 2


def gpu_name():
    """The graphics device behind EEVEE and Workbench."""
    try:
        import gpu
        return f"{gpu.platform.renderer_get()} ({gpu.platform.backend_type_get()})"
    except Exception as error:
        return f"unknown: {error}"


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=ENGINES, required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--samples", type=int, default=64)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=360)
    args = parser.parse_args(argv)

    os.makedirs(args.out, exist_ok=True)
    name = args.engine.lower()
    result = {"engine": args.engine, "ok": False, "blender": bpy.app.version_string}

    try:
        if not bpy.data.filepath:
            build_test_scene()
        scene = bpy.context.scene
        if scene.camera is None:
            raise RuntimeError(f"Scene '{scene.name}' has no active camera")

        result.update(scene=scene.name, camera=scene.camera.name, frame=scene.frame_current)
        set_engine(scene, args.engine)
        result["samples"] = set_samples(scene, args.engine, args.samples)
        if args.engine == "CYCLES":
            result["device"] = enable_cycles_gpu(scene)

        render = scene.render
        render.resolution_x, render.resolution_y = args.width, args.height
        render.resolution_percentage = 100
        settings = render.image_settings
        if hasattr(settings, "media_type"):  # Blender 5: leave video output mode
            settings.media_type = "IMAGE"
        settings.file_format = "PNG"
        path = os.path.abspath(os.path.join(args.out, f"{name}.png"))
        render.filepath = path
        if os.path.exists(path):
            os.remove(path)

        start = time.time()
        bpy.ops.render.render(write_still=True)
        result["seconds"] = round(time.time() - start, 2)

        if not os.path.exists(path):
            raise RuntimeError("Blender finished but wrote no image")
        if args.engine != "CYCLES":
            result["device"] = gpu_name()
        if is_blank(path):
            raise RuntimeError("The image is a single flat colour")
        result.update(ok=True, image=path)
    except Exception as error:
        traceback.print_exc()
        result["error"] = str(error)

    with open(os.path.join(args.out, f"{name}.json"), "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
    print("RENDERBOT_RESULT", json.dumps(result))
    if not result["ok"]:
        sys.exit(1)


main()
