# Save Video with Metadata

Saves a video with date codes in the file name, original and final prompts, and generation settings for each sampling stage.

## Inputs
- `video`: The video to save.
- `filename_prefix`: Supports `strftime`, `%date:yyyy-MM-dd%` and `%Node.widget%`. Default `%Y-%m-%d/%Y-%m-%d - %H.%M.%S`, changeable in Settings for new nodes.
- `format`: Same containers and codecs as the native Save Video.

## Metadata
- `prompt` and `workflow` tags as JSON, same as the native Save Video.
- `final_prompt` and `prompt_wildcarded` store the final and original positive and negative prompts detected in the workflow.
- `generation_settings` stores each detected stage's seed, checkpoint, LoRAs and strengths, sampler, scheduler, steps, CFG and denoise.
