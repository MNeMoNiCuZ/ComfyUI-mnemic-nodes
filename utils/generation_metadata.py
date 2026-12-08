"""Read generation metadata from the part of a ComfyUI graph that feeds a save node."""

import math
from collections import deque

from comfy_execution.graph_utils import is_link

from . import image_save_runtime_hook as hook
from .image_save_runtime_capture import TEXT_KEYS, is_text_encoder


SAMPLERS = {"KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced"}
WILDCARD_PROCESSORS = {
    "MNeMiC_WildcardProcessor", "MNeMiC_WildcardProcessorAdvanced",
    "📝 Wildcard Processor", "📝 Wildcard Processor Advanced",
}
STRING_CONCATS = {"MNeMiC_StringConcat", "🔗 String Concat / Append"}
TAG_LOADERS ={"MNeMiC_LoraTagLoader", "🏷️ LoRA Loader Prompt Tags"}
BATCH_SAMPLERS = {"MNeMiC_BatchWildcardSampler", "🔀 Batch Wildcard Upscale Sampler"}
ZEROED_CONDITIONING = {"ConditioningZeroOut"}
RANDOM_CHECKPOINT ="MNeMiC_LoadRandomCheckpoint"
TAG_LORA_ATTACHMENT = "mnemic.applied_lora_tags"
MODEL_INPUTS = ("model", "MODEL", "model1", "model2", "model_a", "model_b")
CLIP_INPUTS = ("clip", "CLIP", "clip1", "clip2")
SAMPLER_FIELDS = {
    "seed": ("seed", "noise_seed"),
    "sampler": ("sampler_name", "sampler"),
    "scheduler": ("scheduler", "scheduler_name"),
    "steps": ("steps",),
    "cfg": ("cfg", "cfg_scale", "guidance"),
    "denoise": ("denoise", "denoise_strength"),
}


def _json_value(value):
    if isinstance(value, tuple) and value and all(_json_value(item) is not None for item in value):
        return list(value)
    if type(value) in (str, int, bool) or isinstance(value, float) and math.isfinite(value):
        return value
    return None


def _single_or_tuple(values):
    if not values:
        return None
    first = values[0]
    if len(values) == 1 or type(first) in (str, int, float, bool) and all(
        type(value) is type(first) and value == first for value in values[1:]
    ):
        return first
    return tuple(values)


def _used_lora(record, uses_model, uses_clip):
    result = dict(record)
    if not uses_model:
        for key in ("model_strength", "step_ranges", "time"):
            result.pop(key, None)
    if not uses_clip:
        result.pop("clip_strength", None)
    weights = [result[key] for key in ("model_strength", "clip_strength") if key in result]
    for key in ("model_strength", "clip_strength"):
        weight = result.get(key)
        if isinstance(weight, float) and not math.isfinite(weight):
            result.pop(key)
    return result if not weights or any(weight != 0 for weight in weights) else None


def record_resource(node_id, key, value):
    run = hook.metadata_run()
    if run is not None and node_id is not None:
        run["resources"][(str(node_id), key)] = value


class SaveGraph:
    def __init__(self, hidden):
        self.prompt = hidden.prompt
        self.dynamic = getattr(hidden, "dynprompt", None)
        self.save_id = str(hidden.unique_id)
        self.run = hook.metadata_run(self.prompt) if self.prompt is not None else None
        self.executor = self.run["executor"] if self.run else None

    def node(self, node_id):
        if self.dynamic is not None and self.dynamic.has_node(node_id):
            return self.dynamic.get_node(node_id)
        return (self.prompt or {}).get(node_id, {})

    def kind(self, node_id):
        return self.node(node_id).get("class_type", "")

    def inputs(self, node_id):
        return self.node(node_id).get("inputs", {})

    def observed(self, node_id):
        return self.run["inputs"].get(node_id, ({}, set())) if self.run else ({}, set())

    def link(self, node_id, name):
        raw = self.inputs(node_id).get(name)
        if is_link(raw) and isinstance(raw[1], int) and raw[1] >= 0 and name not in self.observed(node_id)[1]:
            return tuple(raw)
        return None

    def cached(self, link):
        cache = getattr(getattr(self.executor, "caches", None), "outputs", None)
        get_local = getattr(cache, "get_local", None)
        if get_local is None:
            return None
        item = get_local(link[0])
        outputs = getattr(item, "outputs", None)
        if outputs is None or link[1] >= len(outputs):
            return None
        group = outputs[link[1]]
        return _single_or_tuple(group) if isinstance(group, (list, tuple)) else group

    def value(self, node_id, name):
        raw = self.inputs(node_id).get(name)
        if not is_link(raw):
            return raw
        observed, _ = self.observed(node_id)
        if name in observed:
            return _single_or_tuple(observed[name])
        link = self.link(node_id, name)
        return self.cached(link) if link else None

    def values(self, node_id, fields):
        result = {}
        for key, aliases in fields.items():
            for alias in aliases:
                value = _json_value(self.value(node_id, alias))
                if value is not None:
                    result[key] = value
                    break
        return result

    def resource(self, node_id, key):
        return self.run["resources"].get((node_id, key)) if self.run else None

    def walk(self, links, fields=None, stop_types=()):
        queue = deque(link for link in links if link)
        seen = set()
        while queue:
            link = queue.popleft()
            if link in seen:
                continue
            seen.add(link)
            yield link
            node_id = link[0]
            if self.kind(node_id) in stop_types:
                continue
            names = fields if fields is not None else self.inputs(node_id)
            queue.extend(parent for name in names if (parent := self.link(node_id, name)))

    def is_sampler(self, node_id):
        kind = self.kind(node_id)
        inputs = self.inputs(node_id)
        return kind in SAMPLERS or (
            "sampler" in kind.lower() and kind not in BATCH_SAMPLERS
            and ("steps" in inputs or "sigmas" in inputs)
            and any(key in inputs for key in ("model", "guider", "latent", "latent_image"))
        )

    def stages(self, media_input):
        root = self.link(self.save_id, media_input)
        if root is None:
            return []
        seen = set()
        ordered = []
        stack = [(root[0], False)]
        while stack:
            node_id, visited = stack.pop()
            if visited:
                if self.is_sampler(node_id):
                    ordered.append(node_id)
                continue
            if node_id in seen:
                continue
            seen.add(node_id)
            stack.append((node_id, True))
            for key in reversed(self.inputs(node_id)):
                if parent := self.link(node_id, key):
                    stack.append((parent[0], False))
        return ordered

    def wildcard_source(self, start):
        originals = []
        text_fields = TEXT_KEYS + (
            "text_l", "STRING", "string", "value", "input", "source",
            "a", "b", "input1", "input2", "input3", "text_a", "text_b",
        )
        for node_id, slot in self.walk([start], text_fields, WILDCARD_PROCESSORS | BATCH_SAMPLERS | STRING_CONCATS):
            kind = self.kind(node_id)
            if kind in STRING_CONCATS:
                parts, wildcarded = [], False
                inputs = self.inputs(node_id)
                for key in sorted((key for key in inputs if key.startswith("string_")), key=lambda key: int(key[7:])):
                    text = self.value(node_id, key)
                    if not isinstance(text, str) or not text:
                        continue
                    source = self.wildcard_source(self.link(node_id, key))
                    wildcarded |= source is not None
                    parts.append(text if source is None else source)
                if wildcarded:
                    delimiter = self.value(node_id, "delimiter")
                    originals.append((delimiter if isinstance(delimiter, str) else "").join(parts))
            elif kind in WILDCARD_PROCESSORS and slot == 0:
                text = self.value(node_id, "wildcard_string")
                if isinstance(text, str):
                    originals.append(text)
            elif kind in BATCH_SAMPLERS and slot == 6:
                text = self.value(node_id, "text")
                if isinstance(text, str):
                    originals.append(text)
        unique = list(dict.fromkeys(originals))
        return unique[0] if len(unique) == 1 else None

    def encoder_prompt(self, start):
        # Text encoders, and model nodes that encode their own prompt text with a CLIP input.
        for node_id, slot in self.walk([start], stop_types=ZEROED_CONDITIONING):
            inputs = self.inputs(node_id)
            named_encoder = is_text_encoder(self.node(node_id))
            if not named_encoder and not any(key in inputs for key in CLIP_INPUTS) and not (
                "positive_prompt" in inputs and "negative_prompt" in inputs
            ):
                continue
            if slot == 1 and ("negative_prompt" in inputs or "negative" in inputs):
                keys = ("negative_prompt", "negative")
            elif slot == 0 or named_encoder:
                keys = TEXT_KEYS + ("positive_prompt", "positive")
            else:
                continue
            for key in keys:
                text = self.value(node_id, key)
                if isinstance(text, str):
                    return text, self.wildcard_source(self.link(node_id, key))
        return None, None

    def conditioning(self, sampler_id):
        if guider := self.link(sampler_id, "guider"):
            return guider[0]
        return sampler_id

    def prompts(self, media_input):
        final, original = {}, {}
        for stage, slot in self.walk([self.link(self.save_id, media_input)]):
            kind = self.kind(stage)
            if self.is_sampler(stage):
                conditioning = self.conditioning(stage)
                positive = (self.link(conditioning, "positive") or self.link(conditioning, "conditioning")
                            or self.link(conditioning, "cond1"))
                negative = self.link(conditioning, "negative")
                for role, link in (("positive", positive), ("negative", negative)):
                    text, source = self.encoder_prompt(link)
                    if text is not None:
                        final[role] = text
                    if source is not None:
                        original[role] = source
            elif kind in BATCH_SAMPLERS and slot == 5:
                for role, key in (("positive", "text"), ("negative", "negative")):
                    if isinstance(text := self.value(stage, key), str):
                        original[role] = text
            if final or original:
                break

        return final, original

    def resources(self, model, conditioning):
        checkpoints, loras = [], []
        seen = set()
        clip_paths = [
            self.link(node, "clip") or self.link(node, "CLIP")
            for node, _ in self.walk(
                self.link(conditioning, key) for key in ("positive", "negative", "conditioning", "cond1", "cond2")
            )
            if is_text_encoder(self.node(node))
        ]
        model_paths = list(self.walk([model], MODEL_INPUTS))
        clip_paths = list(self.walk(clip_paths, CLIP_INPUTS))
        model_nodes = {node_id for node_id, _ in model_paths}
        clip_nodes = {node_id for node_id, _ in clip_paths}
        for node_id, _ in (*reversed(model_paths), *reversed(clip_paths)):
            if node_id in seen:
                continue
            seen.add(node_id)
            kind = self.kind(node_id)
            if node_id in model_nodes:
                for key in ("ckpt_name", "unet_name", "diffusion_model_name", "model_name"):
                    if isinstance(name := self.value(node_id, key), str) and name.lower() not in ("", "none"):
                        checkpoints.append(name)
            if kind == RANDOM_CHECKPOINT and node_id in model_nodes:
                name = self.resource(node_id, "checkpoint") or self.cached((node_id, 3))
                if isinstance(name, str):
                    checkpoints.append(name.replace("\\", "/").rsplit("/", 1)[-1])
            if kind in TAG_LOADERS:
                applied = self.resource(node_id, "loras")
                if applied is None:
                    for output_index in (0, 1):
                        patcher = self.cached((node_id, output_index))
                        patcher = getattr(patcher, "patcher", patcher)
                        attachment = getattr(patcher, "get_attachment", None)
                        if attachment is not None:
                            applied = (attachment(TAG_LORA_ATTACHMENT) or {}).get(node_id)
                            if applied is not None:
                                break
                records = applied or ()
            elif isinstance(name := self.value(node_id, "lora_name"), str) and name.lower() not in ("", "none"):
                strengths = self.values(node_id, {"model_strength": ("strength_model",), "clip_strength": ("strength_clip",)})
                records = [{"name": name, **strengths}]
            else:
                records = []
                for key in self.inputs(node_id):
                    if not key.startswith("lora_"):
                        continue
                    slot = self.value(node_id, key)
                    if isinstance(slot, dict) and slot.get("on") and isinstance(slot.get("lora"), str):
                        strengths = {
                            label: value for label, weight in (
                                ("model_strength", slot.get("strength")),
                                ("clip_strength", slot.get("strengthTwo", slot.get("strength"))),
                            ) if (value := _json_value(weight)) is not None
                        }
                        records.append({"name": slot["lora"], **strengths})
            for record in records:
                if used := _used_lora(record, node_id in model_nodes, node_id in clip_nodes):
                    loras.append(used)
        return list(dict.fromkeys(checkpoints)), loras

    def generation(self):
        result = []
        for node_id in self.stages("video"):
            kind = self.kind(node_id)
            conditioning = self.conditioning(node_id)
            selected = self.values(node_id, SAMPLER_FIELDS)
            selected.update(self.values(node_id, {
                "add_noise": ("add_noise",), "start_at_step": ("start_at_step",),
                "end_at_step": ("end_at_step",), "return_with_leftover_noise": ("return_with_leftover_noise",),
            }))
            if kind in {"KSampler", "KSamplerAdvanced"} and "denoise" not in self.inputs(node_id):
                selected["denoise"] = 1.0
            if kind in {"SamplerCustom", "SamplerCustomAdvanced"} or self.link(node_id, "sigmas"):
                if source := self.link(node_id, "sampler"):
                    sampler = self.value(source[0], "sampler_name")
                    if sampler is None and self.kind(source[0]).startswith("Sampler"):
                        sampler = self.kind(source[0])
                    if (value := _json_value(sampler)) is not None:
                        selected["sampler"] = value
                if noise := self.link(node_id, "noise"):
                    selected.update(self.values(noise[0], {"seed": ("noise_seed",)}))
                    if self.kind(noise[0]) == "DisableNoise":
                        selected["add_noise"] = False
                selected.update(self.values(conditioning, {
                    "cfg": ("cfg",), "cfg_conds": ("cfg_conds",), "cfg_cond2_negative": ("cfg_cond2_negative",),
                }))
                for schedule, _ in self.walk([self.link(node_id, "sigmas")], ("sigmas",)):
                    selected.update({
                        key: value for key, value in self.values(schedule, SAMPLER_FIELDS).items()
                        if key in ("steps", "scheduler", "denoise") and key not in selected
                    })
                    if "scheduler" not in selected and self.kind(schedule).endswith("Scheduler"):
                        selected["scheduler"] = self.kind(schedule)
                actual_steps = self.observed(node_id)[0].get("sigmas_steps")
                if actual_steps:
                    selected["steps"] = _json_value(_single_or_tuple(actual_steps))
                elif (sigmas := self.value(node_id, "sigmas")) is not None and getattr(sigmas, "ndim", None) == 1:
                    selected["steps"] = max(0, len(sigmas) - 1)
            model = self.link(conditioning, "model") or self.link(conditioning, "MODEL")
            checkpoints, loras = self.resources(model, conditioning)
            if checkpoints:
                selected["checkpoint"] = checkpoints[0] if len(checkpoints) == 1 else checkpoints
            if loras:
                selected["loras"] = loras
            if "seed" in selected:
                seed = selected["seed"]
                # Keep 64-bit seeds exact for readers that parse JSON numbers as doubles.
                selected["seed"] = [str(value) for value in seed] if isinstance(seed, list) else str(seed)
            node = self.node(node_id)
            title = node.get("_meta", {}).get("title")
            stage = {"node_id": node_id, "node_type": kind}
            if isinstance(title, str) and title:
                stage["title"] = title
            result.append({**stage, **selected})
        return result
