# 💾 Save Video with Metadata

Saves a video with date codes in the file name, original and final prompts, and generation settings for each sampling stage.

## Inputs

- **video**: The video to save, for example from Create Video.
- **filename_prefix**: Path and name inside the output folder. A `/` makes subfolders. Default `%Y-%m-%d/%Y-%m-%d - %H.%M.%S`: one folder per day, one file per second. The default for new nodes is set in Settings › ⚡MNeMiC Nodes › Save Video with Metadata.
- **format**: Container and codec, the same choices as the native Save Video. Auto uses MOV for ProRes, WebM for AV1 and MP4 otherwise.

## Outputs

- **video**: The input video, unchanged.

## How it works

The file name accepts:

- strftime codes: `%Y` year, `%m` month, `%d` day, `%H` hour, `%M` minute, `%S` second, `%%` a literal %, and the rest of Python's codes.
- `%date:yyyy-MM-dd hh.mm.ss%` as in other save nodes.
- `%Node name.widget%` values from other nodes, and `%width%`, `%height%`, `%year%` and the other native variables.

The prompt graph and workflow are embedded exactly like the native Save Video, as `prompt` and `workflow` container tags holding JSON.

The node follows the video back to the sampler and text encoders, using the same prompt lookup as Save Image with Metadata. It writes the prompts used for generation to `final_prompt` and the text before wildcard expansion to `prompt_wildcarded` when available.

The `generation_settings` tag contains a `stages` list in generation order. Each stage includes its node ID and the available seed, checkpoint, LoRAs and strengths, sampler, scheduler, steps, CFG and denoise. The node reads linked settings from the current run and stores seeds as text to preserve all 64 bits. Unsupported nodes or unavailable linked values can leave fields absent. No tags are written when ComfyUI runs with `--disable-metadata`.

## Examples

```
filename_prefix: %Y-%m-%d/%Y-%m-%d - %H.%M.%S
file:            output/2026-11-23/2026-11-23 - 14.05.31_00001_.mp4
final_prompt:    {"positive": "a red fox in snow", "negative": "blurry"}
```

Read it back with `ffprobe -show_format -of json <file>`: the tags are under `format.tags`.
