---
name: external-dcc-render
description: Render a scene with a user-installed Blender from the command line, then import the result into an OpenDirector project and arrange or export a timeline. Use when a user wants a local, code-generated or 3D video through Blender without cloud generation.
---

# External DCC render workflow

Use this workflow when the user wants an agent-generated scene rendered by a
user-installed Blender and brought into OpenDirector as editable project media.
Reply in the user's language. Do not bundle, install, or upgrade Blender.

This workflow has two layers:

1. The agent writes scene data and a small builder script as working files,
   invokes Blender as an external process, and encodes the rendered frames.
2. The agent uses the shared OpenDirector CLI to register the rendered media,
   create a visible timeline, and export the editable timeline package. MP4
   composition from that timeline runs in the browser.

## Work in small steps

Every response has a limited output budget, and reasoning spends it. A response
that uses the whole budget on planning ends the turn without a tool call, so
nothing is rendered and the project stays empty.

- Decide the scene in a few sentences, then act. Never design the whole scene,
  and never draft the builder script, inside reasoning.
- Write the builder script to disk with a file-write tool call as the first
  substantial step. A file on disk survives an interrupted turn and can be
  edited in place.
- Keep each response short: a few sentences of reasoning, then the next tool
  call. Split a long script into several smaller writes or edits instead of
  one very long response.
- Start with a minimal scene that renders, measure one frame, then add or
  adjust elements from the measured result instead of planning every later
  step in advance.

## Deliverable quality bar

When the user asks for a short video, scene, or cinematic clip without giving
technical limits, deliver a finished-looking film, not a technical proof. A
draft or quick test is acceptable only when the user asks for one or sets fast
parameters; label it as a draft in the report and never present a fast test as
the final result.

### Output target (defaults when the user gives no parameters)

- 1920x1080, 24 fps, 5-7 s (120-168 frames), H.264 `yuv420p`, CRF 14-16,
  `-movflags +faststart`.
- Cycles CPU: adaptive sampling with max samples 32-48, adaptive threshold
  0.04-0.08, minimum samples 8-12, and denoising explicitly off when the build
  has no denoiser.
- After measuring one frame, keep the full render projected under roughly
  110 minutes on the local machine. If it would run longer, shorten the
  duration to at least 5 s or trim sample count to 24 before lowering anything
  else. Only drop below 1080p, 24 fps, or 5 s when the user approves it or the
  measured budget leaves no choice; say so in the report.
- Encode with a light temporal denoise such as `hqdn3d=1.5:1.5:4:4` when the
  source has Monte Carlo noise, and check the encoded file with `ffprobe`.

### Scene craft (applies to every subject)

- Compose in depth: separate foreground, midground, and background with
  overlapping forms, scale change, and tonal separation. Keep a clear focal
  area and use leading lines or layered silhouettes to guide the eye.
- Build physically plausible light: a procedural physical sky (for example a
  Nishita sky) with a visible sun or moon disc where the scene calls for it, a
  directional key light, and warm/cool contrast. When the user names an exact
  palette or asks for a clean graphic look, a deliberate multi-stop gradient
  sky shader is more reliable than a physical sky: map the view height to a
  ColorRamp from horizon color to zenith color and keep the sun as a crisp
  emissive disc with a soft glow.
- Atmosphere is optional, never mandatory. A crisp multi-layer silhouette
  picture with a clean gradient sky needs no haze or mist cards at all. Add
  volumetric mist or translucent cards only when the scene benefits from them,
  keep them subtle and low (see the sanity sheet below), and never let them
  cover the sun, the main silhouette, or the water reflection.
- Give surfaces material variation: procedural noise driving color, roughness,
  and bump avoids flat untextured primitives. Use glossy or water materials
  with real reflections where a surface should reflect the sky or surroundings.
- Add the detail layers that make a place read as real: varied silhouettes,
  secondary props, subtle environmental motion. Avoid a lone cone or cube on an
  empty plane as a final scene.
- Animate the shot: a slow keyframed camera push, pan, or rise, plus moving
  environment elements such as waves, wind sway, or light breathing. A static
  frame with no motion is not a finished clip.
- Prefer a few correct, confident forms over many malformed ones. Two or three
  well-shaped depth layers, one reflective water or ground plane, one clear
  focal silhouette, and one motivated light source read as a finished shot;
  extra half-built props read as broken geometry.
- Frame like a camera: lens around 35-45 mm, eye height about 1.5-3 m above
  the water or ground, horizon inside the frame around 45-55% of image height,
  and the main subject on a rule-of-thirds line. Keep the camera above the
  water plane and make the water plane large enough to reach the horizon.

### A reliable graphic silhouette recipe

For a poster-like scenic clip or whenever the model cannot inspect images, the
most reliable good-looking first pass is layered graphic art, not dense 3D:

1. Camera looks along -Y from just above the water (about 1.2-2 m high), lens
   35-45 mm, level or slightly tilted, with a slow push along Y.
2. World: ColorRamp sky keyed to view height. Deep zenith color at the top,
   rich mid tone, bright warm band just above the horizon. Keep it saturated;
   no pure white or beige wash.
3. Sun or moon: an emissive disc mesh placed far away on the camera's forward
   axis near the horizon (check it projects inside the frame), plus compositor
   glare for a soft glow.
4. Water: one huge plane from the camera to the horizon with a dark glossy
   material (roughness 0.02-0.08) and gentle procedural bump animation so the
   sky, sun, and silhouettes reflect clearly.
5. Silhouettes: two or three depth bands of large, simple, opaque matte shapes
   (roughness 1.0, dark base color): far islands near the horizon, a mid
   headland, and one dark foreground shape anchored to a frame corner. Land
   shapes must rest on the water plane and have proper closed shape. A single
   landmark (lighthouse, pagoda, pavilion, boat) sits on a rule-of-thirds line.
   No mist cards, clouds, particles, or transparent planes are needed.
6. Palette: grade with AgX Medium High Contrast (or Punchy), add compositor
   glare and gentle vignette. Check that the darkest 5% of pixels are dark and
   the brightest 1% are near the sun or its reflection, with strong saturation.

### Solid geometry and material sanity

Most broken agent scenes come from a handful of geometry mistakes. Check them
before spending render time:

- **Closed volumes for solid things.** Mountains, peaks, rocks, buildings,
  hulls, and props must be closed meshes with volume and a base resting on the
  ground or water. A height profile extruded only as a top strip is an open
  canopy: it renders as a thin ribbon or arch with sky visible underneath, not
  as a mountain. Build the sides down to the ground (or use a closed
  heightfield whose border vertices sit at ground level), then confirm the
  mesh volume is clearly positive (evaluate the mesh volume inside Blender)
  and its bounding box reaches the ground. Fix or delete every
  intended-solid mesh whose volume is zero.
- **Explicit materials.** Every visible object needs a material. A default
  white Principled BSDF looks like an untextured default block: give it
  procedural color, roughness, and bump variation, or a deliberate dark
  silhouette material.
- **Translucent atmosphere stays translucent.** Mist, haze, and cloud cards
  are large planes or billboards with noise-driven alpha (transparent mixed
  with emission or volume scatter), usually alpha 0.15-0.6. They must stay
  soft and translucent; a hard, opaque, brightly emissive card reads as a
  solid wall and ruins the shot. Keep cloud cards high and mostly horizontal,
  and keep mist bands low around the water or between ridge layers.
- **Honest scale.** Compare each object's dimensions with its distance from
  the camera. A prop placed very close to the camera becomes a huge block;
  mountains placed too close fill the sky. Keep foreground props small
  silhouettes at the frame edge or bottom, not mid-frame slabs.
- **Atmosphere is a layer, not a veil.** Haze, mist, and cloud cards separate
  depth layers; keep each card's alpha modest (often 0.1-0.35) and leave clear
  space between bands so the sky gradient, sun or moon disc/glow, and dark
  near silhouettes stay visible. Never stack cards into a uniform beige or
  white wash over the whole frame. As a mechanical check, no single card or
  band should cover more than about 15-20% of the frame height; if a horizontal
  strip spans edge to edge and reads flat or opaque, lower its alpha, shrink
  it, or delete it. Clouds should have shape and cover at most
  about a third of the sky; the sky itself shows a real gradient, cooler above
  and warmer near the horizon.
- **Readable contrast and color.** Build a clear tonal range: the brightest
  region is the sun/moon, the sky near the horizon, or its reflection on the
  water; the darkest are near foreground silhouettes; midground layers get
  progressively lighter with haze. Use graded color management (for example
  AgX with a medium-high contrast look), check that the histogram uses both
  shadows and highlights, and verify colors are not washed out. If objective
  stats show everything squeezed into a narrow bright beige band (for example
  1% luminance quantile above about 0.25, or near-white share above about 10%),
  reduce haze, emission, or exposure and deepen the sky and silhouettes before
  committing to the animation.

### Presentation

- Add timeline text overlays for a title and a subtitle (or location/credit
  line) using fonts already installed on the machine; keep them inside safe
  margins with readable contrast. Timeline text cuts in and out; there are no
  fades.
- For a cinematic piece, add a quiet procedurally generated ambient bed (for
  example filtered noise for water or wind, soft tones, sparse synthesized
  chirps) to the timeline audio track when the user asks for ambient sound or
  music-free atmosphere. Keep levels conservative and verify the audio stream
  exists. Never use copyrighted media without an inspectable license.

### Look-dev and verification before the full render

1. Render a still at 960x540 with 16-24 samples at the key moment. Inspect it
   if the model can see images; otherwise do not describe it from imagination.
   Run objective checks and print the numbers:
   - image statistics: mean luminance, quantiles, share of near-black and
     near-white pixels, average saturation and color per image third, and the
     position of the brightest region;
   - camera ray grid: cast rays from the camera through a 9x5 screen grid and
     print which object each ray hits in depth order. Expect sky or thin cloud
     on the top row, distant ridge or mist across the middle band, and water
     or foreground on the bottom corners. A solid prop filling the upper half,
     a large near-white block, or rays entering the underside of a mesh that
     should be solid mean the scene is wrong; fix it before rendering more;
   - object audit: list every mesh's dimensions, material name, and volume
     flag. Zero-volume solids, default white materials, and objects larger
     than their intended depth layer are errors.
   - framing check: the horizon stays inside the frame and moves only gently
     across the animation; at least two depth layers overlap it.
2. Fix the scene and repeat the still until the checks agree with the intended
   composition. Only then render the first, middle, and last frames at low cost
   and confirm the framing stays valid and the motion is visible.
3. Measure one full-quality frame, compute the budget, then run the full
   sequence. Confirm every frame exists before encoding.
4. Extract three frames from the encoded MP4 and verify they are not blank or
   black; report the objective numbers (or visual inspection) plus final
   `ffprobe` specs, render time, and any denoiser or vision limitation.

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
If Blender is missing or older than 3.6, stop and tell the user: this workflow
requires a locally installed Blender, which OpenDirector does not bundle or
install automatically; point them to the official download page
(https://www.blender.org/download/) and briefly note the install steps, then
wait for them to install it. Do not download, install, or upgrade Blender on
the user's behalf, even when asked; continue only after the user has installed
it themselves.

Probe engine, device, and denoiser capabilities by generating a small probe
script at runtime as working project data and running it inside Blender. Keep
the probe under a temporary working path and delete it afterward; do not store
it in the skill directory or commit it to the repository. The probe should
report:

- the Blender version string;
- which render engine identifiers are accepted (`CYCLES`, `BLENDER_EEVEE`, or
  `BLENDER_EEVEE_NEXT`);
- for Cycles, whether the CPU device can be selected, which GPU compute
  backends list devices (`CUDA`, `OPTIX`, `HIP`, `METAL`, `ONEAPI`), and the
  device names for each backend;
- whether the `OPENIMAGEDENOISE` denoiser can be selected.

Run the generated probe in headless mode, for example:

```sh
blender --background --python ./od_caps_probe.py
```

Test Eevee with a tiny real render because a headless build may expose the
engine while failing to create a graphics context. Generate a second runtime
probe that switches to Eevee, sets a 64x36 resolution, renders one still to a
temporary output path, and prints `EEVEE_OK` on success:

```sh
blender --background --python ./od_eevee_probe.py
```

Both probe scripts are working files generated at runtime as project data; the
skill and repository ship only the plain `blender --background --python <file>`
invocation, never bpy script templates.

Read the probe output as facts, not assumptions:

| Capability | How to report it |
| --- | --- |
| Cycles CPU | Available when the probe can select the `CYCLES` engine and its CPU compute device. This is the portable fallback on machines without a GPU. |
| Cycles GPU | Report the device names returned for the backend that lists devices. When every list is empty, state that rendering uses CPU. |
| Eevee | Available only when the engine identifier is accepted and a small render succeeds. Blender releases use `BLENDER_EEVEE` or `BLENDER_EEVEE_NEXT`; report the identifier that worked. Eevee needs a GPU or software GL context; headless runs may fail with `GHOST: unable to initialize` or an EGL/GL error. Retry once, then use Cycles. |
| Denoiser | Report `OPENIMAGEDENOISE` only when the probe can select that denoiser. If selection fails with an error such as `enum "OPENIMAGEDENOISE" not found in ()`, report **no denoiser available** and use the no-denoiser guidance below. Do not claim a denoiser that the probe cannot select. |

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

1. Turn denoising off explicitly in the saved scene before rendering. Some
   builds enable view-layer denoising by default and fail at render time when
   the denoiser is missing.
2. Increase Cycles samples and use adaptive sampling.
3. Limit light paths: total bounces around 2-4, lower diffuse and glossy
   bounces, disable reflective and refractive caustics, and clamp indirect
   light.
4. Simplify lighting with direct sun or less noisy materials.
5. Optionally use an Eevee render when the Eevee probe succeeded.
6. Apply temporal denoising after rendering the frame sequence, for example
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
# The framerate and CRF below are example values; final deliverables follow
# the quality bar defaults above.
ffmpeg -y -framerate 12 -i ./frames/frame_%04d.png \
  -c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart ./render.mp4
ffprobe -v error \
  -show_entries stream=codec_name,width,height,r_frame_rate,nb_frames,duration \
  -of default=nw=1 ./render.mp4
```

### When the model cannot view images

Inspecting a frame needs real image input. When the current model or runtime
cannot read images, do not describe the picture from imagination and do not
claim to have looked at it. Check the frame objectively instead: probe the
file, then compute simple statistics with a script or FFmpeg, such as mean
brightness, the share of dark pixels, the color balance, and the position of
the brightest region. Report those numbers, state that no visual inspection
was possible, and continue from the measurements.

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
environment. Omit `--url` to use the local server registered for the current
data directory, or pass the URL that the running server reports:

```sh
opendirector --url <SERVER_URL> --project <PROJECT_UUID> \
  asset import ./render.mp4 --kind video
```

The import receipt contains `assetId`. Read the registered asset to obtain its
current `revision`, `fingerprint`, and probed `metadata` (including
`durationSeconds`):

```sh
opendirector --url <SERVER_URL> --project <PROJECT_UUID> \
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
opendirector --url <SERVER_URL> --project <PROJECT_UUID> \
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

### Text overlays and ambient audio

A richer timeline can carry extra resources through `data.importedAssets`
(repeat every video, audio, and file resource used by tracks and overlays),
`data.fonts`, and `data.overlays`. All asset references must use the same
immutable `asset` object shape (`assetId`, `revision`, `fingerprint`, `kind`).

- Import a static font file as a project asset with
  `asset import <font-path> --kind file`. Put
  `{"id": "font-1", "title": "<family>", "asset": <file-asset-ref>}` in
  `data.fonts`.
- Add an audio clip on an `audio` track with an explicit `start` and an
  entry in `data.importedAssets`; for example
  `{"id": "audio", "kind": "audio", "title": "Audio", "muted": false, "clips": [{"id": "music-1", "resource": <audio-resource>, "start": 0, "inPoint": 0, "outPoint": <duration>, "speed": 1, "volume": 0.8, "muted": false}]}`.
- Add text through `data.overlays`: each entry has `id`, `start`, `end`,
  `text`, normalized top-left `x` and `y` (0-1), `maxWidth`, `fontId`, and a
  `style` with `fontSize` (in pixels for the timeline resolution), `color`,
  `align`, `lineHeight`, and optional `stroke` (`{"color": "#14110d", "width": 2}`).
  Example title entry:
  `{"id": "title-1", "start": 0.4, "end": 6.5, "text": "<title>", "x": 0.055, "y": 0.775, "maxWidth": 0.6, "fontId": "font-1", "style": {"fontSize": 84, "color": "#ffffff", "align": "left", "lineHeight": 1.2, "stroke": {"color": "#14110d", "width": 2}}}`.
- Text overlays cut in and out; the contract has no text fades. Keep titles
  inside the frame, readable over both bright and dark areas.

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
- The frame inspection method actually used: visual input, or objective
  statistics when the model cannot read images.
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
