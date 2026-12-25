# Manju Storyboard Workbench

[中文文档](README.md) · [Demo export](rainy-teahouse-example.md) · [Report an issue](https://github.com/chenzheqiang862/manju-storyboard-workbench/issues)

A local-first storyboard editor for Chinese comic dramas, AI short films and serialized video production. It organizes production into projects, episodes, scenes and shots, keeping the original script, verbatim dialogue, continuity notes and chosen camera setups together.

The interface and built-in demo are currently in Chinese. The project addresses practical production problems: missed reactions, props and environmental details when adapting scripts; dialogue drift during shot revisions; and continuity across individual shots.

![Storyboard editor with the Rainy Teahouse demo](rainy-teahouse-workbench.png)


## v0.10.0: XYZ camera controls

- Move the camera, objects, actors or selected path keyframes with RGB axis handles: X lateral, Y elevation, Z depth.
- Switch to camera rotation for pitch (±75°), yaw and roll; the live monitor updates immediately. Numeric fields allow precision.
- Select an orange path keyframe to edit its xyz and rotation. Look-at/follow modes control pitch and yaw; roll remains editable. Legacy y stores floor depth (shown as Z in 3D). Old records default to target-based yaw and zero roll.

## Quick start

Python 3.14 is recommended; the application uses the Python standard library. Download the repository and run from its root:

```sh
python server.py --port 8765 --open
```

Open `http://127.0.0.1:8765/` if the browser does not open automatically. On Windows, you can also double-click `启动工作台.cmd`. Stop the existing server before starting another one on the same port.

## Try the demo

1. Select the built-in Rainy Teahouse (`雨夜茶馆`) project in the left panel.
2. Open the first shot and edit its action description. Wait for autosave, lock the shot, then reload to confirm that the edit and lock persist.
3. Export the storyboard using the Markdown export button. Compare with the [sample export](rainy-teahouse-example.md).

## Features

- Import a Chinese script or an existing storyboard from text or Markdown.
- Organize and search episodes, scenes, shots, original text and dialogue.
- Record shot size, camera position, angle, movement, sound bridges, cuts and estimated duration.
- Keep approved shots and dialogue locked when adopting new candidate plans.
- Identify missing visual and audio details; review suggestions before adoption.
- Explore narrative directing strategies for openings, dialogue, confrontation, exploration, action, reveals, endings and transitions.
- Save work in local SQLite and resume from the last editing position.
- Export shooting plans as Markdown.

## Director strategy engine

Open the **导演策略** (Director Strategy) tab to explore local recommendations based on the segment's position in its episode and keyword cues in the title, source script and existing shots. Override the narrative stage and scene type manually. Five opening strategies cover a mystery question, world-building, character introduction, visual spectacle and immediate conflict.

Set a target duration of 0.5–90 seconds (15 by default, one decimal place) to preview suggested framing, relative pacing, narrative purpose, evidence and limitations. Very short inserts receive one priority beat rather than an overcrowded template. The preview warns if existing shot audio or timing exceeds the target.

Contiguous script headings such as `0—5秒｜Opening` and `5—12秒｜Turning point` enable a per-section emotion-cue path and directing strategy sequence. Use the source duration for a composite plan; explicit source boundaries are not stretched. Compound strategies cover spectacle plus conflict, sudden loss, action plus emotion, flashback time cuts and comedic contrast. Choose up to two auxiliary strategies alongside a main strategy; they add directing constraints, not extra full-length timelines. All previews are heuristic and advisory, not predictions of retention or guarantees of feasibility. Recommendations require no API key and do not modify the script or current shots.

Select **用于双方案搭配** to pass the strategy to the existing candidate-plan workflow; optional custom directing notes can be added there. Offline generation still uses the existing local framing rules, whereas AI generation receives the strategy as an additional model prompt. Generated candidates remember the chosen strategy and duration, and adoption remains explicit.

## Optional AI integration

Editing, locking, saving, searching and exporting do not require an API key. For model-assisted adaptation or shot planning, configure an OpenAI-compatible endpoint (such as OpenAI, DeepSeek or a compatible local server). Set the following environment variables explicitly to match your provider:

| Variable | Purpose |
| --- | --- |
| `WORKBENCH_LLM_API_KEY` | Model provider API key |
| `WORKBENCH_LLM_BASE_URL` | Compatible API base URL |
| `WORKBENCH_LLM_MODEL` | Model name |

Alternatively copy `config/llm.config.example.json` to `config/llm.config.json` and fill in the provider settings, or use the model configuration dialog.

## Storyboard audit (v0.3.0 feature)

Open **分镜审查 (Storyboard audit)** in the right-hand panel. Leave the target blank to use a contiguous timecoded source when available, or enter 0.5–90 seconds. Local review highlights real field conflicts, estimated timing risks, dialogue bindings, composition and lip-sync, and explicit continuity problems; weaker textual cues remain review items. Filter by severity, inspect evidence, or jump to the relevant shot. Auditing does not edit the project or unlock shots.

Optional AI deep review sends the selected segment and adjacent boundary shots to the configured provider only when requested, and may incur API costs. It can suggest checks for narrative causality, props, injuries, blocking, light and temporal transitions. Each displayed suggestion must cite exact supplied text; the model's interpretation is not verified. This review does not inspect generated footage, prove visual continuity or guarantee quality. Re-run when the source or shots change.

## Director production studio (v0.9.0, retains v0.4-v0.8)

Open **导演制作台 v0.9 (Director production studio)** in the top bar. Production notes use the existing project/episode/segment/shot IDs and are saved separately in the same local SQLite database without overwriting approved scripts or locked shot fields.

### Dynamic camera director (v0.9)

- 13 built-in moves with adjustable magnitude: dolly, truck, pan, orbit, pedestal, zoom and actor follow. Existing actor keys are preserved when a preset replaces camera keys; inserting orbit waypoints can change eased pacing.
- Switch between linear and smooth time-aware camera paths; enable orange path nodes to drag key positions and adjust their height. Playback, monitor, timeline previews and WebM use the same motion sampler.
- Free camera, look-at target and fixed-relative-position tracking modes. Tracking relies on recorded actor motion, respects room boundaries, and does not yet perform collision avoidance or synthesize walking animation.
- Five real rendered, clickable time samples, plus time-coded Chinese motion descriptions integrated into the existing video prompt for adopted stages. Original dialogue remains intact.
- Legacy projects default to linear, free camera. No additional runtime or AI API is required.

### AI-assisted set modelling and camera coverage (v0.8)

Expand the modelling panel in the 3D studio. Describe a scene, choose room dimensions and use the offline template planner or explicitly invoke the already-configured AI model. The model may incur API usage and returns a bounded, editable component JSON blueprint, not executable code.

- Layouts work without additional software as geometric placeholders. With an explicitly configured Sculta CLI, the adapter compiles validated parameters into original Sculta-Pipe scripts and imports individual self-contained GLB components. Adjust their position, rotation, size and elevation independently; imported GLB sizes are measured in metres, constrained to the editor's range.
- Optional independently installed [Sculta](https://github.com/wrong-nebula/sculta) (Node.js 18+) is never bundled or automatically downloaded. Launch with an explicit absolute path:

```powershell
python server.py --port 8765 --open --sculta-cli "C:\path\to\node_modules\sculta-3d\bin\sculta.mjs"
```

Alternatively set `SCULTA_CLI` before launch. Local-only modelling endpoints bound request sizes, component counts and execution time. Do not expose the local workbench to an untrusted network.

- The coverage planner estimates wide, medium, close, high-angle, reverse and over-the-shoulder cameras using subject positions, perspective and approximate geometry obstruction; it prioritizes the existing axis side. Review the warning text and visually confirm all shots. Apply a chosen camera explicitly or export a single PNG contact sheet of the same set without changing the shot.
- Geometric previs only: complex offline shapes are placeholders, and the camera heuristic does not guarantee photorealistic output, exact framing or occlusion. Up to 20 blueprint components, 100 objects per shot, 4 MiB per GLB, 16 MiB per production record.

### New: 3D previs and animated blocking

- The bundled Three.js engine runs locally with no npm install, CDN or API key (WebGL is required; the original 2D blocking remains available). Drag actors, props, camera or aim point in the free viewport and watch the live shot camera. Adjust focal length, pitch, height, aspect, orientation and coarse lighting presets.
- Pose original geometric mannequins with seven pose presets and fifteen editable XYZ joints. Stage primitive props, furniture and locally imported self-contained, uncompressed GLB 2.0 props (up to 4 MiB per file, 16 MiB total production document). No third-party assets or compressed model decoders are bundled. GLBs are saved as project prop assets, not rigged actors. Use only assets you have rights to distribute.
- Set an initial keyframe, scrub the timeline, apply the preview to the edit state, change blocking/pose/lens/camera, and record another keyframe. Up to 24 keys per shot with linear or eased interpolation. Play the previs, export PNG or use as geometric first/last reference; WebM export is silent and depends on browser MediaRecorder support. Copy the previous shot's final keyframe state to continue blocking; keys are not copied. Adopted motion keys are added to manual prompt exports while approved dialogue remains unchanged.
- Import MediaPipe 33-point world-landmarks JSON for an approximate mannequin pose. Optionally run `python tools/extract_pose.py last-frame.png --model pose_landmarker.task --output pose.json` in a separate supported Python environment with MediaPipe and a local model installed. No model weights, automatic video analysis or exact 3D reconstruction are bundled. Review resulting poses manually.
- Export the current segment as a 24fps OTIO planning timeline with missing-media clip placeholders. No footage is bound or rendered; editor compatibility must be validated before relying on interchange.

Back up the database before upgrading; existing v0.6 records are supported, but older versions may discard new fields if you edit/save with them. See [third-party notices](THIRD_PARTY_NOTICES.md) for the pinned renderer and interoperability details.

- **Camera blocking and framing (v0.5):** load the sample stage; drag the camera, aim point, people or props on the floor plan and see an immediate perspective framing preview. Adjust lens (10–200mm equivalent), camera height, pitch, aspect ratio, room dimensions, object dimensions and facing. The preview shows approximate screen position, front/side/back orientation, distance and frame-edge risks. Choose two asset-linked actors to establish a 180-degree axis; cross-shot comparison requires the same scene, same actor positions and an explicitly continuous transition. Copy a preceding shot's blocking to plan a reverse shot. Sample staging is excluded from video prompts until explicitly adopted. This is static geometric visualization, not photoreal footage, accurate material/lighting/occlusion simulation or automatic camera-motion playback.
- **Assets and continuity (v0.4):** create character, scene, prop, costume, voice or other references with names, file/reference labels, notes and optional local PNG/JPEG/WebP images (≤1 MiB per image; 16 MiB production-document limit). Voice references are text labels only. Record character start/end wardrobe, injury, props, emotion and stance, carry a previous shot's end state or end frame into the next shot, and mark intentional time/scene jumps.
- **Timeline and prompts (v0.4–v0.5):** drag or use arrows to draft a new shot order, then explicitly apply it to the existing storyboard. Planning durations remain independent of approved timing. Generate a manual Seedance or generic video prompt for a shot/segment, preserving recorded dialogue and listing reference assignments, stage geometry and frame notes. Copy or download text; there is no automatic video model call.
- **Review, story threads and costs (v0.6):** review explicitly recorded neighboring states across segments and episodes, manage manual setup/payoff notes, record production status, acceptance notes and actual generation attempts. Summaries count entered expenses only and calculate rejection rate from evaluated attempts. Historical costs remain in the project even after a shot is archived/deleted. Missing data is not proof of continuity and actual footage is not analyzed.

Export production data separately as JSON (including reference images). Production data does not automatically migrate with the existing Markdown export, chapter archive or project duplication; previous records for archived/deleted shots remain in the project production backup. Concurrent saves use revision checks to avoid silently overwriting another tab's changes.

## Data and security

Project data lives in `data/workbench.db`. Keep regular backups with the server stopped. The application is designed for a trusted, local workstation; do not expose it to the public internet. When AI features are enabled, relevant script content may be sent to the configured provider. Do not share confidential scripts, your keys or the `data/` directory. Never commit `config/llm.config.json`.

## Development and feedback

Run the offline regression tests from the repository root:

```sh
python -m unittest discover -s tests -v
node --test tests/test_production_geometry.js tests/test_previs_logic.js
```

Node.js is optional and is only needed for the JavaScript geometry regression tests, not for running the workbench.

For bug reports or feature requests, please include a small anonymized example, expected behavior, actual behavior and your Python/OS versions. See [contribution guidelines](CONTRIBUTING.md).

## License

[MIT](LICENSE).
