# Spine MCP

Turns a layered PSD into a rigged, skinned and animated Spine project. Built for Spine 4.3.26 on Windows.
Every change opens in the Spine window, so you can watch it happen.

## Setup

```
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e .
```

Start Claude Code in this folder and approve the `spine` server. Its settings are in `.mcp.json`:

| Setting | Meaning |
|---|---|
| `SPINE_EXE` | Path to `Spine.com` |
| `SPINE_VERSION` | Editor version every command uses |
| `SPINE_LIVE_VIEW` | `on` opens every change in the Spine window, `off` works silently |

## Tools

| Tool | What it does |
|---|---|
| `inspect_psd` | Lists tiers and parts, and shows one tier on a pixel grid and every part by itself |
| `import_psd` | Starts a project from a PSD; every tier becomes a skin |
| `open_project` | Starts a project from a copy of an existing `.spine` file |
| `describe_project` | Lists bones, slots, skins, animations, events and constraints |
| `set_rig` | Sets bones, stiff and bending parts, IK and physics |
| `move_pivot` | Moves the point the game places on the battlefield; rig, animations and skins stay |
| `set_size` | Sets how big the monster is in the game |
| `add_skin` | Adds a PSD tier as a skin, matching layers to parts by name |
| `set_animation` | Creates or replaces one animation, with any event names |
| `preview` | Renders frames with the real Spine editor |
| `show_in_spine` | Opens the project in the Spine window with one skin switched on |
| `play_in_spine` | Plays one animation in a loop in the Spine window, without using the mouse |
| `look_at_spine` | Takes a picture of the Spine window to check it |
| `save_spine` | Writes a new numbered `.spine` file for the artist |
| `export_unity` | Checks the project, then exports JSON, atlas and pages |

## PSD layers

- `[folder]` or `[skin]` on a group: a tier. Its layers are the parts.
- `[merge]` on a group: one flattened part.
- `[ignore]`: skipped. If every tier sits in an `[ignore]` group, all of them are used.
- Use the same part names in every tier.

## Project folder

- `skeleton.json`, `layout.json`: the working copy.
- `image/<skin>/<part>.png`: the pictures.
- `<name>_v001.spine`, `_v002`, ...: saved versions. They are never overwritten.
- `<name>_live_<number>.spine`: what the Spine window shows. It is replaced on every change, so do not edit it.

## Limits

- Parts with colour-adjustment layers or layer effects are reported, because they may look different from Photoshop.
- Opening an artist's `.spine` file loses what Spine does not export. The tool lists those parts.
- `set_rig` works only on projects started from a PSD. An artist's rig is kept as it is.
- `play_in_spine` sends Spine's own shortcuts from `Spine/hotkeys.txt` to its window. Windows only.
- If a person has unsaved work in the Spine window, nothing is opened over it. They must save it first.
- A skin part that does not fit the base mesh gets its own mesh. If an artist animated that mesh point by point, the part is cut instead and reported.
- Files saved by 4.3 cannot be opened in the 4.2 editor. `export_unity` can still write 4.2 data for the game.

## License

MIT, see `LICENSE`. This project is not affiliated with Esoteric Software. It contains no part of Spine: you need your own
licensed copy of Spine Professional.
