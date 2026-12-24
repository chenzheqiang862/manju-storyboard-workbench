# Manju Storyboard Workbench

[中文文档](README.md) · [Demo export](rainy-teahouse-example.md) · [Report an issue](https://github.com/chenzheqiang862/manju-storyboard-workbench/issues)

A local-first storyboard editor for Chinese comic dramas, AI short films and serialized video production. It organizes production into projects, episodes, scenes and shots, keeping the original script, verbatim dialogue, continuity notes and chosen camera setups together.

The interface and built-in demo are currently in Chinese. The project addresses practical production problems: missed reactions, props and environmental details when adapting scripts; dialogue drift during shot revisions; and continuity across individual shots.

![Storyboard editor with the Rainy Teahouse demo](rainy-teahouse-workbench.png)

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

## Data and security

Project data lives in `data/workbench.db`. Keep regular backups with the server stopped. The application is designed for a trusted, local workstation; do not expose it to the public internet. When AI features are enabled, relevant script content may be sent to the configured provider. Do not share confidential scripts, your keys or the `data/` directory. Never commit `config/llm.config.json`.

## Development and feedback

Run the offline regression tests from the repository root:

```sh
python -m unittest discover -s tests -v
```

For bug reports or feature requests, please include a small anonymized example, expected behavior, actual behavior and your Python/OS versions. See [contribution guidelines](CONTRIBUTING.md).

## License

[MIT](LICENSE).
