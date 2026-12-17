---
name: blender-render
description: Render a scene with a user-installed Blender from the command line, then import the result into an OpenDirector project and arrange or export a timeline. Use when a user wants a local, code-generated or 3D video through Blender without cloud generation.
---

# Blender render workflow

Use this workflow when the user wants an agent-generated scene rendered by a
user-installed Blender and brought into OpenDirector as editable project media.
Reply in the user's language. Do not bundle, install, or upgrade Blender.

This workflow has two layers:

1. The agent writes scene data and a small builder script as working files,
   invokes Blender as an external process, and encodes the rendered frames.
2. The agent uses the shared OpenDirector CLI to register the rendered media,
   create a visible timeline, and export the editable timeline package. MP4
   composition from that timeline runs in the browser.

## Compliance constraints

- **Process-outside invocation:** orchestration code runs outside Blender and
  produces data for Blender to operate on. Blender is executed to read and
  process that data.
- **No Blender Python API in orchestration code:** never `import bpy` in code
  running outside Blender. Any bpy script runs only inside
  `blender --background --python ...` and is generated at runtime as working
  project data. Do not distribute bpy script templates in the repository.
- **No bundled Blender binary:** detect a user-installed Blender only. Do not
  download or redistribute Blender.
- **No endorsement claim:** mention Blender descriptively, for example "works
  with Blender". Do not use the Blender name or logo to imply endorsement.
- **Traceable third-party assets:** models, materials, HDRIs, textures, and
  audio must have inspectable licenses, preferably CC0. Record the source and
  license for each asset and remind the user to confirm the license terms before
  distributing the result.

## 1. Detect Blender and probe capabilities

Find the executable before assuming it exists. Check `PATH` and common
installation locations for the current platform.

```sh
command -v blender
blender --version
```

```powershell
Get-Command blender -ErrorAction SilentlyContinue
blender --version
```

Common locations when `PATH` has no entry:

| Platform | Typical locations |
| --- | --- |
| Linux | `/usr/bin/blender`, `/usr/local/bin/blender`, snap or distribution package paths |
| macOS | `/Applications/Blender.app/Contents/MacOS/Blender`, Homebrew installs |
| Windows | `C:\Program Files\Blender Foundation\Blender <version>\blender.exe` |

Treat **Blender 3.6 LTS or newer** as the minimum. Report the exact version.
If Blender is missing or older than 3.6, stop and tell the user what to
install; do not attempt a bundled download.

Probe engine, device, and denoiser capabilities with an inline expression that
runs inside Blender. Use a temporary output path only when testing Eevee.

```sh
blender --background --python-expr "
import bpy, json
s = bpy.context.scene
out = {'version': bpy.app.version_string}
for e in ('CYCLES', 'BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
    try:
        s.render.engine = e
        out['engine_' + e] = s.render.engine
    except Exception:
        out['engine_' + e] = 'unavailable'
try:
    s.render.engine = 'CYCLES'
    s.cycles.device = 'CPU'
    out['cycles_cpu'] = s.cycles.device
    p = bpy.context.preferences.addons['cycles'].preferences
    found = {}
    for t in ('CUDA', 'OPTIX', 'HIP', 'METAL', 'ONEAPI'):
        try:
            p.compute_device_type = t
            p.get_devices()
            found[t] = [d.name for d in p.devices if d.type != 'CPU']
        except Exception:
            found[t] = 'unavailable'
    out['gpu_devices'] = found
except Exception as exc:
    out['cycles'] = str(exc)
try:
    s.render.engine = 'CYCLES'
    s.cycles.denoiser = 'OPENIMAGEDENOISE'
    out['denoiser'] = 'OPENIMAGEDENOISE'
except Exception:
    out['denoiser'] = 'unavailable'
print('CAPS=' + json.dumps(out))
"
```

Test Eevee with a tiny real render because a headless build may expose the
engine while failing to create a graphics context:

```sh
blender --background --python-expr "
import bpy
s = bpy.context.scene
s.render.engine = 'BLENDER_EEVEE'
s.render.resolution_x = 64
s.render.resolution_y = 36
s.render.resolution_percentage = 100
s.render.filepath = './eevee_probe.png'
bpy.ops.render.render(write_still=True)
print('EEVEE_OK')
"
```

Read the probe output as facts, not assumptions:

| Capability | How to report it |
| --- | --- |
| Cycles CPU | Available when setting `ENGINE=CYCLES` and `scene.cycles.device = 'CPU'` succeeds. This is the portable fallback on machines without a GPU. |
| Cycles GPU | Report the device names returned for the backend that lists devices. When every list is empty, state that rendering uses CPU. |
| Eevee | Available only when the engine identifier is accepted and a small render succeeds. Blender releases use `BLENDER_EEVEE` or `BLENDER_EEVEE_NEXT`; report the identifier that worked. Eevee needs a GPU or software GL context; headless runs may fail with `GHOST: unable to initialize` or an EGL/GL error. Retry once, then use Cycles. |
| Denoiser | Report `OPENIMAGEDENOISE` only when assigning `scene.cycles.denoiser = 'OPENIMAGEDENOISE'` succeeds. If assignment raises `enum "OPENIMAGEDENOISE" not found in ()`, report **no denoiser available** and use the no-denoiser guidance below. Do not claim a denoiser that the probe cannot select. |

Engine capabilities are reported separately: Eevee requires a GPU/GL context,
while Cycles can render on CPU alone, more slowly.

## 2. Set a render budget before the full animation

Render one frame first and measure the actual time. Use the measured frame time
to choose resolution, samples, frame rate, and duration before committing to
the whole animation.

```sh
blender --background scene.blend -o ./frames/frame_ -F PNG -f 1
```

Measure with a shell timer or the Blender `Time:` line, then estimate:

`estimated seconds = frame_count * measured seconds_per_frame`

Order-of-magnitude reference on a 16-core CPU without a GPU (scene-dependent;
always replace these numbers with the local single-frame measurement):

| Engine and setting | Approximate frame time |
| --- | --- |
| Cycles CPU, 1920x1080, 64 samples, adaptive sampling | 55-130 s per frame |
| Cycles CPU, 1280x720, 64 samples | about 25 s per frame |
| Eevee, 1920x1080, 32 samples, software GL | about 58 s per frame |

A small test scene at 480x270, 8 Cycles CPU samples, 12 fps, 24 frames rendered
in about 14 s after Blender startup, averaging roughly 0.5 s per frame. Use
that only as a sanity scale for tiny test renders; real scenes with complex
geometry or lighting take longer.

Budget rules:

- Prefer a lower resolution and fewer samples for a first proof; raise them
  after inspecting a frame.
- Keep draft frame rates and durations small (for example 12 fps for a 2 s
  sample) and increase them for the final deliverable only when the measured
  budget allows it.
- Check that the chosen output dimensions match the timeline `width` and
  `height`, and the frame rate matches the encoded MP4 and timeline `fps`.

### When no denoiser is available

The probe determines the answer; never silently enable denoising that the build
cannot select. When OpenImageDenoise and other denoisers are unavailable:

1. Increase Cycles samples and use adaptive sampling.
2. Limit light paths: `max_bounces` around 2-4, lower diffuse/glossy bounces,
   disable reflective and refractive caustics, and clamp indirect light.
3. Simplify lighting with direct sun or less noisy materials.
4. Optionally use an Eevee render when the Eevee probe succeeded.
5. Apply temporal denoising after rendering the frame sequence, for example
   with FFmpeg `atadenoise` or `hqdn3d`, and inspect the encoded result.

State explicitly in the report that no denoiser was available and which
mitigation was used.

## 3. Build scene data and save a `.blend`

Prefer data-driven output: have the agent write a builder script into the
working directory at runtime, run it with Blender, and save a `.blend` file.
The builder script and scene data are working project data and are not
committed to the OpenDirector repository.

```sh
blender --background --python ./build_scene.py -- ./scene.blend 480 270 8 24 12
blender --background ./scene.blend -o ./frames/frame_ -F PNG -f 1
```

Conventions:

- Keep the working directory outside the OpenDirector repository, for example
  `./work/`, `./scene.blend`, `./frames/`, and `./render.mp4`.
- Set resolution, frame range, frame rate, engine, samples, color management,
  and output format inside the saved `.blend` so the render command uses the
  saved data.
- For deterministic renders, pin engine, samples, resolution, frame range,
  seed, and color management in the saved scene.
- When loading external models, materials, HDRIs, or audio, record each source
  URL or file path and its license next to the working files, and prefer CC0.

## 4. Render from the command line

Use `blender --background` with the saved `.blend`. Render an image sequence,
inspect frames, then encode to H.264 MP4 with FFmpeg. The sequence is
recoverable and lets you resume from the first missing frame instead of
restarting the full animation.

```sh
blender --background ./scene.blend -o ./frames/frame_ -F PNG -a
ffmpeg -y -framerate 12 -i ./frames/frame_%04d.png \
  -c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart ./render.mp4
ffprobe -v error \
  -show_entries stream=codec_name,width,height,r_frame_rate,nb_frames,duration \
  -of default=nw=1 ./render.mp4
```

Useful variants:

- Resume a partial sequence by rendering a frame range with `-s` and `-e`, or
  render a single missing frame with `-f`.
- A Blender build with FFmpeg output support can write a movie directly with
  `-F FFMPEG` and scene output settings. Confirm the produced file with
  `ffprobe`; the PNG sequence plus FFmpeg path is the default because it is
  inspectable and resumable.
- Keep Blender stdout/stderr in a log file. A non-zero exit code or missing
  final frame means the render failed; do not pass an incomplete sequence to
  OpenDirector.

Failure checks:

- `GHOST: unable to initialize` or GL/EGL errors with Eevee: retry once, then
  render with Cycles CPU.
- Denoiser assignment error: report no denoiser and apply the no-denoiser
  guidance from section 2.
- Missing output frames: verify frame numbering, output path, frame range, and
  file permissions; rerun the missing range.
- Media mismatch: compare `ffprobe` width, height, frame rate, and duration
  with the intended timeline settings before importing.

## 5. Import media and create the OpenDirector timeline

The OpenDirector CLI talks to the same project service as the UI. Select the
server and project explicitly when they are not already provided by the
environment:

```sh
opendirector --url http://127.0.0.1:19000 --project <PROJECT_UUID> \
  asset import ./render.mp4 --kind video
```

The import receipt contains `assetId`. Read the registered asset to obtain its
current `revision`, `fingerprint`, and probed `metadata` (including
`durationSeconds`):

```sh
opendirector --url http://127.0.0.1:19000 --project <PROJECT_UUID> \
  query object.get --object-id <ASSET_UUID>
```

Important CLI behavior:

- Global options `--url` / `OPENDIRECTOR_API_URL` choose the server and
  `--project` / `OPENDIRECTOR_PROJECT_ID` choose the project. Placement of global
  options is before the subcommand.
- Asset references in timeline documents are immutable versions:
  `assetId`, `revision`, `kind`, and `fingerprint` must come from the actual
  imported asset record.
- Mutating commands accept `--operation-id UUID` for idempotent retries. Reuse
  the same identity and input after an unknown delivery; a different input is
  rejected as a conflict.

Create a visible timeline in one command. Save a command document with a fresh
timeline document ID and a fresh canvas item ID. This example matches the
validated contract; replace every value with identities from the actual
project:

```json
{
  "type": "timeline.create",
  "payload": {
    "document": {
      "id": "<FRESH_TIMELINE_DOCUMENT_UUID>",
      "projectId": "<PROJECT_UUID>",
      "kind": "timeline",
      "data": {
        "fps": 12,
        "width": 480,
        "height": 270,
        "tracks": [
          {
            "id": "visual",
            "kind": "visual",
            "title": "Visual",
            "muted": false,
            "clips": [
              {
                "id": "<FRESH_CLIP_UUID>",
                "resource": {
                  "asset": {
                    "assetId": "<RENDERED_ASSET_UUID>",
                    "revision": 1,
                    "kind": "video",
                    "fingerprint": "sha256:<REGISTERED_FINGERPRINT>"
                  },
                  "title": "Blender render",
                  "durationSeconds": 2.0
                },
                "inPoint": 0,
                "outPoint": 2.0,
                "speed": 1,
                "volume": 1,
                "muted": false
              }
            ]
          }
        ]
      }
    },
    "itemId": "<FRESH_CANVAS_ITEM_UUID>",
    "title": "Blender timeline",
    "position": { "x": 200, "y": 200 }
  }
}
```

```sh
opendirector --url http://127.0.0.1:19000 --project <PROJECT_UUID> \
  timeline create --file timeline.json
```

Timeline contract rules to check before submitting:

- `data.tracks` must include exactly one `visual` track. Visual clips play in
  sequence; audio clips need explicit starts and must not overlap on one track.
- `outPoint` must not exceed the source duration recorded in the asset
  metadata. Use the probed duration rather than guessing from the intended
  duration.
- `fps`, `width`, and `height` describe the composition; keep them consistent
  with the rendered source.
- `timeline create` creates the editable timeline document and its canvas node
  together. Use the receipt to confirm the created `canvas_item` and
  `editor_document`.

To place an asset on the canvas for inspection, use the shared command with
explicit canvas coordinates:

```sh
opendirector --project <PROJECT_UUID> canvas add-material \
  --asset <ASSET_UUID> --x 0 --y 0 --title "Blender render"
```

To export an exact saved timeline revision as an editable package:

```sh
opendirector --project <PROJECT_UUID> timeline export \
  --editor-id <TIMELINE_DOCUMENT_UUID> --revision 1 \
  --output ./capture.timeline.zip
```

`timeline export` and `timeline import` exchange an editable `.timeline.zip`
package containing the timeline document and retained resources. They do not
produce an MP4.

## 6. Produce MP4 output in the browser

MP4 composition for an OpenDirector timeline runs in the web frontend. The
renderer (`renderTimelineMp4`, using mediabunny and WebCodecs H.264) is invoked
from the timeline node's **Output video** action or the timeline editor's
**Render MP4** action. The browser page must stay open during rendering. There
is no CLI command that exports a timeline directly to MP4.

Browser workflow:

1. Start or locate the OpenDirector server that serves the built frontend and
   API for the same project data.
2. Open the project canvas in a browser.
3. Select the timeline node and run **Output video** (or open the timeline
   editor and run **Render MP4**).
4. Keep the tab open until the render finishes and the output is published to
   the canvas. The result is registered as a rendered video asset linked to the
   timeline document revision, with provenance pointing to the source assets.
5. Verify the published asset with the project snapshot or `query object.get`:
   `provenance.source` should be `rendered`, and the width, height, duration,
   and frame rate should match the timeline. Download the video asset if the
   user needs a local file.

For headless verification on a Linux host, Chromium can run WebCodecs H.264
encoding with a software renderer. Launch it with `--no-sandbox` only in the
controlled local test environment, wait for the `timeline.publishRender`
command to return `applied`, then fetch the published asset bytes and inspect
them with `ffprobe`. Report any browser availability limitation or render error
directly; the render is not complete until a real MP4 asset exists.

## 7. End-to-end verification checklist

Record actual commands, outputs, and timings for every step:

- Blender executable path and exact `blender --version` result.
- Capability probe output: Cycles CPU status, listed GPU devices, engine that
  worked, and denoiser result (including "no denoiser available" when true).
- Scene data path (`.blend`), render engine, resolution, samples, frame rate,
  frame count, and single-frame timing used for the budget.
- Render command, elapsed time, encoded MP4 path, size, codec, dimensions,
  duration, and `ffprobe` result.
- `asset import` command and returned `assetId`; asset revision and
  fingerprint from `query object.get`.
- `timeline create` command and the created timeline document and canvas item
  IDs.
- Browser MP4 render outcome, published `videoItemId` and asset ID, provenance
  (`rendered`), and whether the bytes were opened or probed.
- `timeline export` command and output `.timeline.zip` path when requested.
- Any capability that was unavailable, with the measured limitation and the
  fallback actually used.
