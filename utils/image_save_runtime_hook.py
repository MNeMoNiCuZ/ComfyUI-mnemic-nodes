import functools
import inspect
from contextvars import ContextVar

current_prompt = {}
current_extra_data = {}
prompt_executer = None
current_save_node_id = None
_installed = False
_metadata_run = ContextVar("mnemic_metadata_run", default=None)
_METADATA_SAVERS = {
    "MNeMiC_SaveVideo", "MNeMiC_ImageSaveWithMetadata", "💾 Save Image With Metadata",
}


def metadata_run(prompt=None):
    run = _metadata_run.get()
    return run if run is not None and (prompt is None or run["prompt"] is prompt) else None


def _wrap_metadata_run(function):
    from comfy.cli_args import args

    def start(executor, prompt):
        run = None
        if not args.disable_metadata and any(node.get("class_type") in _METADATA_SAVERS for node in prompt.values()):
            run = {"executor": executor, "prompt": prompt, "inputs": {}, "resources": {}}
        return _metadata_run.set(run)

    if inspect.iscoroutinefunction(function):
        @functools.wraps(function)
        async def run(self, prompt, *args, **kwargs):
            token = start(self, prompt)
            try:
                return await function(self, prompt, *args, **kwargs)
            finally:
                _metadata_run.reset(token)
    else:
        @functools.wraps(function)
        def run(self, prompt, *args, **kwargs):
            token = start(self, prompt)
            try:
                return function(self, prompt, *args, **kwargs)
            finally:
                _metadata_run.reset(token)
    return run


def _capture_metadata_inputs(function, is_link):
    @functools.wraps(function)
    def run(inputs, class_def, unique_id, execution_list=None, dynprompt=None, *args, **kwargs):
        result = function(inputs, class_def, unique_id, execution_list, dynprompt, *args, **kwargs)
        active = _metadata_run.get()
        if active is None or dynprompt is None or getattr(execution_list, "dynprompt", None) is not dynprompt:
            return result

        values = {}
        missing = {key for key, raw in inputs.items() if is_link(raw)} & result[1].keys()
        for key, group in result[0].items():
            if key not in inputs or not is_link(inputs[key]) or key in missing or not group:
                continue
            if key == "sigmas" and all(getattr(value, "ndim", None) == 1 for value in group):
                values["sigmas_steps"] = tuple(max(0, len(value) - 1) for value in group)
            elif all(type(value) in (str, int, float, bool) for value in group):
                values[key] = tuple(group)
        active["inputs"][str(unique_id)] = (values, missing)
        return result
    return run


def _prefix_function(function, prefunction):
    @functools.wraps(function)
    def run(*args, **kwargs):
        prefunction(*args, **kwargs)
        return function(*args, **kwargs)
    return run


def _pre_execute(self, prompt, prompt_id, extra_data=None, execute_outputs=None):
    global current_prompt, current_extra_data, prompt_executer
    current_prompt = prompt
    current_extra_data = extra_data or {}
    prompt_executer = self


def _make_pre_get_input_data(target_class_name: str):
    def _pre_get_input_data(inputs, class_def, unique_id, *args, **kwargs):
        global current_save_node_id
        try:
            cls_name = getattr(class_def, "__name__", "")
            if cls_name == target_class_name:
                current_save_node_id = str(unique_id)
        except Exception:
            pass
    return _pre_get_input_data


def install_runtime_hooks(target_class_name: str = "ImageSaveWithMetadata"):
    global _installed
    if _installed:
        return

    import execution
    from comfy_execution.graph_utils import is_link

    execution.PromptExecutor.execute = _prefix_function(execution.PromptExecutor.execute, _pre_execute)
    if hasattr(execution.PromptExecutor, "execute_async"):
        execution.PromptExecutor.execute_async = _wrap_metadata_run(execution.PromptExecutor.execute_async)
    else:
        execution.PromptExecutor.execute = _wrap_metadata_run(execution.PromptExecutor.execute)
    execution.get_input_data = _capture_metadata_inputs(
        _prefix_function(execution.get_input_data, _make_pre_get_input_data(target_class_name)), is_link,
    )

    # mirror source-node compatibility shim for execution list caches
    try:
        from comfy_execution.graph import ExecutionList

        def _exec_list_get_output_cache(self, input_unique_id, unique_id):
            return self.output_cache.get(input_unique_id)

        if not hasattr(ExecutionList, "get_output_cache"):
            ExecutionList.get_output_cache = _exec_list_get_output_cache
    except Exception:
        pass

    # compatibility shim for cache objects used by execution.get_input_data
    try:
        from comfy_execution.caching import HierarchicalCache, LRUCache, NullCache

        def _cache_get_cache(self, input_unique_id, unique_id):
            try:
                return self.get_local(input_unique_id)
            except Exception:
                return None

        def _null_get_cache(self, input_unique_id, unique_id):
            return None

        if not hasattr(HierarchicalCache, "get_cache"):
            HierarchicalCache.get_cache = _cache_get_cache
        if not hasattr(LRUCache, "get_cache"):
            LRUCache.get_cache = _cache_get_cache
        if not hasattr(NullCache, "get_cache"):
            NullCache.get_cache = _null_get_cache

        # some versions call get_output_cache instead of get_cache
        if not hasattr(HierarchicalCache, "get_output_cache"):
            HierarchicalCache.get_output_cache = _cache_get_cache
        if not hasattr(LRUCache, "get_output_cache"):
            LRUCache.get_output_cache = _cache_get_cache
        if not hasattr(NullCache, "get_output_cache"):
            NullCache.get_output_cache = _null_get_cache
    except Exception:
        pass

    _installed = True
