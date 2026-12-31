"""Renders one job in a Blender of its own, so the open window never waits.
Started by execution.py with a temporary copy of the project and a job file. The project itself is never opened or changed."""
import json
import os
import re
import sys
import threading
import time

import bpy
import numpy as np

with open(sys.argv[-1], encoding="utf-8") as f:
    job = json.load(f)


def follow(parent):
    while os.getppid() == parent:                            # the window was closed: nobody waits for this picture any more
        time.sleep(1)
    os._exit(3)


if os.name != "nt":
    threading.Thread(target=follow, args=(os.getppid(),), daemon=True).start()
scene = bpy.data.scenes[job["scene"]]
for name, file in job["pixels"].items():                     # textures painted or generated since the last save
    image, px = bpy.data.images.get(name), np.load(file)
    if image and len(image.pixels) == px.size:
        image.pixels.foreach_set(px)
        image.update()


def tell(stats, *_):
    """Blender is silent in the background. EEVEE reports every 25 samples, Cycles more often."""
    m = re.search(r"(\d+)\s*/\s*(\d+)", str(stats))
    if m:
        print("PROGRESS %s/%s" % m.groups(), flush=True)


bpy.app.handlers.render_stats.append(tell)
r = scene.render
if job["camera"]:
    for m in scene.timeline_markers:                         # a camera tied to a marker would win over the one asked for
        m.camera = None
    scene.camera = bpy.data.objects[job["camera"]]
if job["width"] and job["height"]:
    r.resolution_x, r.resolution_y, r.resolution_percentage = job["width"], job["height"], 100
if job["samples"] and r.engine == 'CYCLES':
    scene.cycles.samples = job["samples"]
elif job["samples"] and r.engine == 'BLENDER_EEVEE':
    scene.eevee.taa_render_samples = job["samples"]
if r.engine == 'CYCLES' and job["cycles"] != 'NONE':
    p = bpy.context.preferences.addons["cycles"].preferences
    p.compute_device_type = job["cycles"]
    p.get_devices()
    for d in p.devices:
        d.use = True
if hasattr(r.image_settings, "media_type"):
    r.image_settings.media_type = 'IMAGE'
r.image_settings.file_format = job["format"]
r.use_file_extension = False
r.filepath = job["out"]
if job["last"] is None:
    scene.frame_set(job["first"])
    bpy.ops.render.render(write_still=True, scene=scene.name)
else:
    r.use_file_extension = True
    scene.frame_start, scene.frame_end, scene.frame_step = job["first"], job["last"], 1
    bpy.ops.render.render(animation=True, scene=scene.name)
print("RENDER_JOB_DONE", flush=True)
