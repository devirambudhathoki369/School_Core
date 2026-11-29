"""Several tools in a row, each taking what the one before it made. `check` is the web server's too."""

from . import registry
from .errors import ToolError

MOST_STEPS = 12


def check(steps):
    """The steps with their options cleaned, or what is wrong with them."""
    if not isinstance(steps, list) or not steps:
        raise ToolError("Add at least one step.")
    if len(steps) > MOST_STEPS:
        raise ToolError(f"The most a workflow can have is {MOST_STEPS} steps.")
    out, kind = [], None
    for n, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ToolError("A step could not be read.")
        spec = registry.get(step.get("tool"))
        if not spec["chain"] and not (n == 0 and spec["code"] == "merge"):
            raise ToolError(f"{spec['title']} cannot be a step in a workflow.")
        if spec["assets"] and (step.get("options") or {}).get("kind") == "image":
            raise ToolError("A watermark in a workflow has to be words.")
        if n and kind not in spec["accepts"]:
            raise ToolError(f"{spec['title']} cannot follow {out[-1]['title']}, which makes a {kind.upper()} file.")
        if spec["code"] == "crop" and (step.get("options") or {}).get("mode", "area") == "area":
            raise ToolError("Crop in a workflow has to cut the margins or the empty space.")
        out.append({"tool": spec["code"], "title": spec["title"], "options": registry.clean_options(spec, step.get("options"))})
        kind = spec["makes"]
    return out


def run(ctx, sources, options):
    from .common import Context, Source, clean_stem, out_path, results
    from .runner import call

    steps = check(options["steps"])
    current = list(sources)
    first = registry.get(steps[0]["tool"])
    for source in current:
        if source.ext not in first["accepts"]:
            raise ToolError(f"This workflow starts with {first['title']}, which does not take {source.name}.")
    for n, step in enumerate(steps):
        spec = registry.get(step["tool"])
        inner = Context(ctx.folder / f"step-{n}", progress=lambda done, total, text="", n=n: ctx.progress(n, len(steps), f"Step {n + 1} of {len(steps)}: {text}"), secrets=ctx.secrets)
        ctx.progress(n, len(steps), f"Step {n + 1} of {len(steps)}: {spec['title']}")
        size = spec["max_files"]
        for start in range(0, len(current), size):
            call(spec["engine"], inner, current[start:start + size], step["options"])
        made = results(inner)
        if not made:
            raise ToolError(f"{spec['title']} made nothing.")
        for text in inner.notes:
            ctx.note(text)
        current = [Source(path, path.name) for path in made]
    for source in current:
        target = out_path(ctx, clean_stem(source.stem), source.ext)
        source.path.replace(target)
