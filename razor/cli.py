"""Razor Agent CLI — provider-agnostic execution runtime."""

from __future__ import annotations

import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from razor import __version__
from razor.config import RazorConfig
from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope
from razor.providers.llm.mimo import MiMoProvider
from razor.providers.llm.openai import OpenAIProvider

console = Console()


@click.group(invoke_without_command=True)
@click.option("--config", "-c", type=click.Path(), help="Path to config file")
@click.option("--debug", is_flag=True, help="Enable debug mode")
@click.version_option(version=__version__, prog_name="razor")
@click.pass_context
def main(ctx, config, debug):
    """Razor Agent — Provider-agnostic autonomous execution runtime."""
    ctx.ensure_object(dict)
    cfg = RazorConfig.from_file(config) if config else RazorConfig.default()
    if debug:
        cfg.debug = True
    ctx.obj["config"] = cfg
    ctx.obj["engine"] = ExecutionEngine(config=cfg)

    engine = ctx.obj["engine"]
    for pc in cfg.providers:
        if pc.name.startswith("mimo"):
            engine.register_provider(MiMoProvider(api_key=pc.api_key, is_free=pc.is_free))
        elif pc.name == "openai":
            engine.register_provider(OpenAIProvider(api_key=pc.api_key))

    if ctx.invoked_subcommand is None:
        welcome = (
            f"[bold cyan]Razor Agent[/bold cyan] {__version__}\n"
            "[dim]Provider-agnostic autonomous execution runtime[/dim]\n\n"
            "Run [bold]razor --help[/bold] for commands"
        )
        console.print(Panel.fit(welcome, title="Welcome", border_style="cyan"))


@main.command()
@click.argument("task")
@click.option("--mode", type=click.Choice(["procedural", "hybrid", "agentic"]), help="Force execution mode")
@click.option("--budget", type=float, help="Cost ceiling in USD")
@click.pass_context
def run(ctx, task, mode, budget):
    """Execute a task through Razor Agent."""
    engine = ctx.obj["engine"]
    envelope = TaskEnvelope(
        user_input=task,
        source="cli",
        budget={"cost_ceiling_usd": budget} if budget else {},
    )
    if mode:
        envelope.constraints["forced_mode"] = mode

    with console.status("[cyan]Planning execution...[/cyan]"):
        result = engine.run(envelope)

    status_color = {
        "completed": "green",
        "failed": "red",
        "partial": "yellow",
        "blocked": "orange3",
    }.get(result.status, "white")

    razorcut = result.razorcut_report or {}
    delta = result.delta_report or {}
    savings_line = ""
    if razorcut:
        savings_line = (
            f"\n[bold]RazorCut:[/bold] raw={razorcut.get('raw_tokens', 0)}, "
            f"compressed={razorcut.get('compressed_tokens', 0)}, "
            f"saved={razorcut.get('saved_tokens', 0)}, "
            f"ratio={razorcut.get('compression_ratio', 1.0):.2f}"
        )
    if delta:
        savings_line += (
            f"\n[bold]RazorDelta:[/bold] similarity={delta.get('similarity', 0):.2f}, "
            f"reused={len(delta.get('reused_trace_ids', []))}, "
            f"changed_tokens={delta.get('changed_tokens_estimate', 0)}"
        )

    body = (
        f"[bold]Task:[/bold] {task}\n"
        f"[bold]Status:[/bold] [{status_color}]{result.status}[/{status_color}]\n"
        f"[bold]Mode:[/bold] {result.mode_used}\n"
        f"[bold]Cost:[/bold] ${result.cost_estimate_usd:.4f}\n"
        f"[bold]Latency:[/bold] {result.latency_ms}ms\n"
        f"[bold]Tokens:[/bold] in={result.token_usage['input']}, out={result.token_usage['output']}"
        f"{savings_line}\n"
        f"[bold]Summary:[/bold] {result.summary}"
    )
    console.print()
    console.print(Panel(body, title="Execution Result", border_style=status_color))

    if result.failure:
        console.print(f"[red]Failure:[/red] {result.failure}")


@main.command()
@click.argument("task")
@click.pass_context
def plan(ctx, task):
    """Show execution plan for a task without running it."""
    engine = ctx.obj["engine"]
    envelope = TaskEnvelope(user_input=task, source="cli")

    retrieval = engine._retrieve_context(envelope)
    plan_obj = engine.planner.plan(envelope, retrieval)
    route = engine.router.route(plan_obj, envelope)

    decomp = "yes" if plan_obj.needs_decomposition else "no"
    body = (
        f"[bold]Task:[/bold] {task}\n"
        f"[bold]Mode:[/bold] {plan_obj.mode}\n"
        f"[bold]Model:[/bold] {plan_obj.selected_model}\n"
        f"[bold]Route:[/bold] {route.provider}\n"
        f"[bold]Est. Cost:[/bold] ${plan_obj.estimated_cost_usd:.4f}\n"
        f"[bold]Est. Tokens:[/bold] {plan_obj.estimated_tokens}\n"
        f"[bold]Decomposition:[/bold] {decomp}\n"
        f"[bold]Reasoning:[/bold] {plan_obj.reasoning_summary}"
    )
    console.print()
    console.print(Panel(body, title="Execution Plan", border_style="blue"))


@main.command()
@click.pass_context
def status(ctx):
    """Show system status and telemetry."""
    cfg = ctx.obj["config"]

    table = Table(title="Razor Agent Status")
    table.add_column("Component", style="cyan")
    table.add_column("Status", style="green")
    table.add_column("Details", style="dim")

    table.add_row("Config", "Loaded", f"{len(cfg.providers)} providers")
    table.add_row("Mode", cfg.default_mode, "-")
    table.add_row("Telemetry", "Enabled" if cfg.telemetry else "Disabled", "-")
    table.add_row("Budget", f"${cfg.budget.cost_ceiling_usd or 'unlimited'}", f"prefer_procedural={cfg.budget.prefer_procedural}")

    console.print()
    console.print(table)


@main.command()
@click.pass_context
def providers(ctx):
    """List registered providers."""
    engine = ctx.obj["engine"]
    registry = engine.provider_registry

    table = Table(title="Registered Providers")
    table.add_column("Name", style="cyan")
    table.add_column("Kind", style="magenta")
    table.add_column("Model", style="green")
    table.add_column("Available", style="yellow")
    table.add_column("Free", style="blue")

    for p in registry.list():
        table.add_row(
            p.name,
            p.kind,
            p.model or "-",
            "yes" if p.is_available() else "no",
            "yes" if p.is_free else "no",
        )

    console.print()
    console.print(table)

    # Also show summary
    available = [p for p in registry.list() if p.is_available()]
    console.print(f"\n[bold]{len(available)}/{len(registry.list())} providers available[/bold]")


@main.command()
@click.pass_context
def skills(ctx):
    """List procedural skills grouped by status."""
    engine = ctx.obj["engine"]
    registry = engine.skill_registry

    all_skills = registry.list_all()
    grouped: dict[str, list] = {"active": [], "candidate": [], "degraded": [], "failed": []}
    for sk in all_skills:
        st = sk.get("status", "candidate")
        if st in grouped:
            grouped[st].append(sk)

    total = len(all_skills)
    for status_name, items in grouped.items():
        if not items:
            continue
        table = Table(title=f"Skills — {status_name} ({len(items)})")
        table.add_column("ID", style="dim")
        table.add_column("Title", style="cyan")
        table.add_column("Stability", style="green")
        table.add_column("Success", style="yellow")
        table.add_column("Failure", style="red")
        table.add_column("Created", style="dim")
        for sk in items:
            table.add_row(
                sk.get("skill_id", "")[:24],
                (sk.get("title") or "")[:40],
                f"{sk.get('stability_score', 0.0):.2f}",
                str(sk.get("success_count", 0)),
                str(sk.get("failure_count", 0)),
                sk.get("created_at") or "-",
            )
        console.print()
        console.print(table)

    console.print(f"\n[bold]{total} total skills[/bold]")


@main.command()
@click.pass_context
def traces(ctx):
    """Show recent execution traces."""
    engine = ctx.obj["engine"]
    stats = engine.tracer.stats()

    console.print()
    console.print(Panel(
        f"[bold]Total Events:[/bold] {stats['total_events']}\n"
        f"[bold]By Mode:[/bold] {stats.get('by_mode', {})}\n"
        f"[bold]By Status:[/bold] {stats.get('by_status', {})}",
        title="Trace Statistics",
        border_style="violet",
    ))


@main.command()
@click.option("--task-type", default=None, help="Filter by task type")
@click.pass_context
def bench(ctx, task_type):
    """Show RazorBench provider value rankings."""
    engine = ctx.obj["engine"]
    rows = engine.bench.stats(task_type=task_type)
    table = Table(title="RazorBench Providers")
    table.add_column("Provider", style="cyan")
    table.add_column("Task", style="magenta")
    table.add_column("Success", style="green")
    table.add_column("Cost", style="red")
    table.add_column("Latency", style="dim")
    table.add_column("Runs", style="yellow")
    for r in rows:
        table.add_row(
            r["provider"],
            r["task_type"],
            f"{r['success_rate']:.2f}",
            f"${r['avg_cost']:.4f}",
            f"{r['avg_latency']:.0f}ms",
            str(r["total_runs"]),
        )
    console.print()
    console.print(table)

    if rows and task_type is None:
        task_types = sorted({r["task_type"] for r in rows})
        summary = []
        for task in task_types:
            best = engine.bench.best_provider(task_type=task)
            if best:
                summary.append(
                    f"[bold]{task}[/bold]: {best['provider']} "
                    f"(success={best['success_rate']:.2f}, cost=${best['avg_cost']:.4f}, latency={best['avg_latency']:.0f}ms)"
                )
        if summary:
            console.print()
            console.print(Panel("\n".join(summary), title="Top Provider by Task", border_style="green"))



@main.command()
@click.argument("trace_id")
@click.pass_context
def replay(ctx, trace_id):
    """Show RazorReplay timeline for a trace."""
    engine = ctx.obj["engine"]
    summary = engine.replay.dry_run_summary(trace_id)
    steps = engine.replay.timeline(trace_id)
    body = [f"Trace: {trace_id}", f"Steps: {summary['steps']}", f"Replayable: {summary['replayable']}"]
    for idx, step in enumerate(steps, 1):
        body.append(f"{idx}. {step.component} / {step.event} / {step.status}")
    console.print()
    console.print(Panel("\n".join(body), title="RazorReplay", border_style="yellow"))


@main.command()
@click.argument("task")
@click.pass_context
def compose(ctx, task):
    """Decompose a multi-step task and execute each subtask."""
    engine = ctx.obj["engine"]
    from razor.runtime.planner import TaskEnvelope
    envelope = TaskEnvelope(user_input=task, source="cli")

    with console.status("[cyan]Composing and executing subtasks...[/cyan]"):
        result = engine.compose(envelope)

    status_color = {"completed": "green", "partial": "yellow", "failed": "red"}.get(result.status, "white")
    lines = [
        f"[bold]Task:[/bold] {task}",
        f"[bold]Status:[/bold] [{status_color}]{result.status}[/{status_color}]",
        f"[bold]Subtasks:[/bold] {result.summary}",
        f"[bold]Total Cost:[/bold] ${result.total_cost_usd:.4f}",
        f"[bold]Total Tokens:[/bold] {result.total_tokens}",
        f"[bold]Tokens Saved:[/bold] {result.tokens_saved}",
        "",
    ]
    for sub in result.subtasks:
        color = "green" if sub.status in ("completed", "partial") else "red"
        lines.append(f"  [{color}]{sub.index + 1}. {sub.instruction[:60]}[/{color}] → {sub.status}")
        if sub.result:
            lines.append(f"     {str(sub.result)[:120]}")
    console.print()
    console.print(Panel("\n".join(lines), title="RazorCompose Result", border_style=status_color))


@main.group()
def context():
    """RazorContext workspace memory commands."""
    pass


@context.command("index")
@click.argument("path", default=".")
@click.option("--force", is_flag=True, help="Force re-index all files")
@click.pass_context
def context_index(ctx, path, force):
    """Index a workspace for persistent project memory."""
    engine = ctx.obj["engine"]
    with console.status("[cyan]Indexing workspace...[/cyan]"):
        snap = engine.context.index(path, force=force)
    console.print()
    console.print(Panel(
        f"[bold]Workspace:[/bold] {snap.workspace_id}\n"
        f"[bold]Root:[/bold] {snap.root_path}\n"
        f"[bold]Files:[/bold] {snap.file_count}\n"
        f"[bold]Dependencies:[/bold] {', '.join(snap.dependencies) or 'none'}",
        title="RazorContext — Indexed",
        border_style="cyan",
    ))


@context.command("delta")
@click.argument("path", default=".")
@click.pass_context
def context_delta(ctx, path):
    """Show changed/new/deleted files since last index."""
    engine = ctx.obj["engine"]
    delta = engine.context.delta(path)
    lines = [
        f"[bold]Changed:[/bold] {len(delta['changed'])}",
        f"[bold]New:[/bold] {len(delta['new'])}",
        f"[bold]Deleted:[/bold] {len(delta['deleted'])}",
        f"[bold]Total Tracked:[/bold] {delta['total_tracked']}",
        f"[bold]Delta Count:[/bold] {delta['delta_count']}",
    ]
    for f in delta["changed"][:5]:
        lines.append(f"  ~ {f}")
    for f in delta["new"][:5]:
        lines.append(f"  + {f}")
    for f in delta["deleted"][:5]:
        lines.append(f"  - {f}")
    console.print()
    console.print(Panel("\n".join(lines), title="RazorContext — Delta", border_style="yellow"))


@context.command("summary")
@click.argument("path", default=".")
@click.pass_context
def context_summary(ctx, path):
    """Show workspace summary from index."""
    engine = ctx.obj["engine"]
    s = engine.context.summary(path)
    lines = [
        f"[bold]Workspace:[/bold] {s['workspace_id']}",
        f"[bold]Root:[/bold] {s['root_path']}",
        f"[bold]Files:[/bold] {s['file_count']}",
        f"[bold]Size:[/bold] {s['total_size_bytes'] // 1024} KB",
        f"[bold]Languages:[/bold]",
    ]
    for lang, count in sorted(s["languages"].items(), key=lambda x: -x[1])[:10]:
        lines.append(f"  {lang}: {count}")
    console.print()
    console.print(Panel("\n".join(lines), title="RazorContext — Summary", border_style="blue"))


@main.command()
@click.option("--module", required=True, help="Python import path module:object for provider/tool")
@click.option("--kind", type=click.Choice(["provider", "tool"]), required=True)
@click.option("--name", required=True)
@click.pass_context
def plugin(ctx, module, kind, name):
    """Load a custom plugin by import path."""
    from razor.plugins import PluginSpec
    engine = ctx.obj["engine"]
    loaded = engine.load_plugins([PluginSpec(name=name, kind=kind, import_path=module)])
    console.print(Panel(f"Loaded: {', '.join(loaded) or 'none'}", title="RazorPlugin"))


@main.command()
@click.argument("query")
@click.option("--limit", default=10, type=int)
@click.pass_context
def memory_search(ctx, query, limit):
    """Search semantic/episodic memory."""
    engine = ctx.obj["engine"]
    hits = engine.search_memory(query, limit=limit)
    lines = [f"{i+1}. [{h.source}] {h.key} | score={h.score:.3f} | {str(h.value)[:120]}" for i, h in enumerate(hits)]
    console.print(Panel("\n".join(lines) or "No hits", title="RazorMemoryIndex"))


@main.command()
@click.option("--cases-file", type=click.Path(exists=True), required=True)
@click.pass_context
def eval(ctx, cases_file):
    """Run RazorEval cases from JSON list."""
    import json
    from razor.eval import EvalCase
    engine = ctx.obj["engine"]
    cases = [EvalCase(**c) for c in json.loads(Path(cases_file).read_text())]
    results = engine.evaluate(cases)
    summary = engine.eval.summary(results)
    console.print(Panel(str(summary), title="RazorEval Summary"))





@main.command()
@click.option("--path", "-p", default="~/.config/razor/config.yaml", help="Config file path")
def init(path):
    """Initialize Razor Agent with default config."""
    config_path = Path(path).expanduser()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = RazorConfig.default()
    cfg.to_file(config_path)
    console.print(f"[green]Config initialized at[/green] {config_path}")


if __name__ == "__main__":
    main()
