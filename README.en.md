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
- Save work in local SQLite and resume from the last editing position.
- Export shooting plans as Markdown.

## Optional AI integration

Editing, locking, saving, searching and exporting do not require an API key. For model-assisted adaptation or shot planning, configure an OpenAI-compatible endpoint (such as OpenAI, DeepSeek or a compatible local server). Set the following environment variables explicitly to match your provider:

| Variable | Purpose |
| --- | --- |
| `WORKBENCH_LLM_API_KEY` | Model provider API key |
| `WORKBENCH_LLM_BASE_URL` | Compatible API base URL |
| `WORKBENCH_LLM_MODEL` | Model name |

Alternatively copy `config/llm.config.example.json` to `config/llm.config.json` and fill in the provider settings, or use the model configuration dialog.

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
