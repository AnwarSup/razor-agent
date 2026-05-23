"""Razor Agent CLI — provider-agnostic execution runtime."""

from __future__ import annotations

import json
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

    # Provider registration handled by Engine.__init__ via ProviderFactory
    # No duplicate registration needed here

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
@click.option("--file", "-f", "context_file", type=click.Path(exists=True), help="Include file content as context")
@click.option("--context", "-c", "extra_context", type=str, help="Additional context string")
@click.pass_context
def run(ctx, task, mode, budget, context_file, extra_context):
    """Execute a task through Razor Agent."""
    engine = ctx.obj["engine"]
    
    # Build user_input with optional file/context
    user_input = task
    if context_file:
        try:
            file_content = Path(context_file).read_text(encoding="utf-8")
            user_input = f"{task}\n\n--- File: {context_file} ---\n{file_content}\n--- End File ---"
        except Exception as e:
            console.print(f"[red]Error reading file:[/red] {e}")
            return
    elif extra_context:
        user_input = f"{task}\n\n--- Context ---\n{extra_context}\n--- End Context ---"
    
    envelope = TaskEnvelope(
        user_input=user_input,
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
    """List active procedural skills."""
    engine = ctx.obj["engine"]
    registry = engine.skill_registry

    import sqlite3
    db_path = registry.db_path
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT skill_id, title, stability_score, success_count, status FROM skills WHERE status IN ('active', 'candidate') ORDER BY stability_score DESC LIMIT 20"
        ).fetchall()

    table = Table(title="Procedural Skills")
    table.add_column("ID", style="dim")
    table.add_column("Title", style="cyan")
    table.add_column("Stability", style="green")
    table.add_column("Success", style="yellow")
    table.add_column("Status", style="magenta")

    for r in rows:
        table.add_row(r["skill_id"][:20], r["title"][:40], f"{r['stability_score']:.2f}", str(r["success_count"]), r["status"])

    console.print()
    console.print(table)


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
    rows = engine.bench.rank(task_type=task_type, limit=20)
    table = Table(title="RazorBench Rankings")
    table.add_column("Provider", style="cyan")
    table.add_column("Model", style="green")
    table.add_column("Task", style="magenta")
    table.add_column("Runs", style="yellow")
    table.add_column("Success", style="green")
    table.add_column("Verify", style="blue")
    table.add_column("Cost", style="red")
    table.add_column("Latency", style="dim")
    for r in rows:
        table.add_row(
            r["provider"],
            r["model"] or "-",
            r["task_type"],
            str(r["runs"]),
            f"{r['success_rate']:.2f}",
            f"{r['avg_verify']:.2f}",
            f"${r['avg_cost']:.4f}",
            f"{r['avg_latency']:.0f}ms",
        )
    console.print()
    console.print(table)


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
        lines.append(f"  [{color}]{sub.index + 1}. {sub.instruction[:60]}[/{color}] \u2192 {sub.status}")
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
        title="RazorContext \u2014 Indexed",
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
    console.print(Panel("\n".join(lines), title="RazorContext \u2014 Delta", border_style="yellow"))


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
        "[bold]Languages:[/bold]",
    ]
    for lang, count in sorted(s["languages"].items(), key=lambda x: -x[1])[:10]:
        lines.append(f"  {lang}: {count}")
    console.print()
    console.print(Panel("\n".join(lines), title="RazorContext \u2014 Summary", border_style="blue"))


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


CHECK = "\u2713"
CROSS = "\u2717"
EMDASH = "\u2014"


@main.command()
@click.argument("message", required=False, default="")
@click.option("--to", "-t", default=None, help="Target: 'telegram:chat_id', 'whatsapp:+62812', 'wecom:webhook_key'")
@click.option("--all", "-a", "send_all", is_flag=True, help="Send to all configured platforms")
@click.option("--list", "-l", "list_platforms", is_flag=True, help="List configured platforms")
@click.pass_context
def notify(ctx, message, to, send_all, list_platforms):
    """Send a notification to Telegram / WhatsApp / WeChat Work.

    Examples:

        razor notify "Hello World" --to telegram:123456

        razor notify "System alert" --all

        cat result.txt | razor notify --to telegram
    """
    import os
    from razor.notifications.dispatch import send_message as _send_msg, notify as _notify, list_configured

    if list_platforms:
        configured = list_configured()
        lines = [f"  {name}: {CHECK if ok else CROSS}" for name, ok in sorted(configured.items())]
        console.print(Panel("\n".join(lines) or "No platforms registered", title="Razor Notifications Config Status"))
        return

    if not message and not sys.stdin.isatty():
        message = sys.stdin.read().strip()

    if not message and not send_all:
        console.print("[red]Error:[/red] No message provided. Pipe input or specify a message argument.")
        return

    if send_all:
        results = _notify(message)
    elif to:
        results = [_send_msg(to, message)]
    else:
        to_env = os.getenv("RAZOR_NOTIFY_DEFAULT", "telegram")
        results = [_send_msg(to_env, message)]

    for r in results:
        icon = CHECK if r.success else CROSS
        clr = "green" if r.success else "red"
        console.print(f"  {icon} [{clr}]{r.platform}[/] {EMDASH} {r.detail}")


@main.command()
@click.option("--path", "-p", default="~/.config/razor/config.yaml", help="Config file path")
def init(path):
    """Initialize Razor Agent with default config."""
    config_path = Path(path).expanduser()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = RazorConfig.default()
    cfg.to_file(config_path)
    console.print(f"[green]Config initialized at[/green] {config_path}")


@main.command()
def doctor():
    """Validate Razor Agent environment and configuration."""
    import os
    import shutil
    from rich.table import Table

    checks: list[tuple[str, bool, str]] = []

    # 1. Python version
    py_ok = sys.version_info >= (3, 11)
    checks.append(("Python >= 3.11", py_ok, f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"))

    # 2. Required env vars
    env_vars = ["OPENAI_API_KEY", "ANTHROPIC_API_KEY", "FREEMODEL_API_KEY", "MIMO_API_KEY"]
    found_any = False
    for ev in env_vars:
        val = os.environ.get(ev)
        if val:
            found_any = True
            checks.append((f"Env: {ev}", True, f"set ({len(val)} chars)"))
    if not found_any:
        checks.append(("Env: any LLM API key", False, "none found"))

    # 3. Disk space
    stat = shutil.disk_usage("/")
    free_gb = stat.free / (1024 ** 3)
    disk_ok = free_gb > 1.0
    checks.append(("Disk space > 1 GB", disk_ok, f"{free_gb:.1f} GB free"))

    # 4. Database writable
    from razor.storage.backend import Backend
    try:
        db = Backend()
        with db.write() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS _doctor_check (id INTEGER)")
            conn.execute("DROP TABLE IF EXISTS _doctor_check")
        checks.append(("Database writable", True, "OK"))
    except Exception as e:
        checks.append(("Database writable", False, str(e)[:60]))

    # 5. httpx available
    try:
        import httpx  # noqa: F401
        checks.append(("httpx installed", True, "OK"))
    except ImportError:
        checks.append(("httpx installed", False, "pip install httpx"))

    # 6. Provider availability (distinguish real vs stub)
    from razor.providers.factory import ProviderFactory
    try:
        providers = ProviderFactory.from_env()
        real_avail = []
        stub_only = []
        for p in providers:
            if p.is_available():
                # Check if provider has real API key (not just stub mode)
                has_key = getattr(p, '_api_key', None) or getattr(p, 'api_key', None)
                if has_key:
                    real_avail.append(p)
                else:
                    stub_only.append(p)
        
        if real_avail:
            checks.append(("LLM providers (real)", True, f"{len(real_avail)} with API key"))
        if stub_only:
            checks.append(("LLM providers (stub)", True, f"{len(stub_only)} free stub (no API key)"))
        if not real_avail and not stub_only:
            checks.append(("LLM providers", False, "none available"))
    except Exception as e:
        checks.append(("LLM providers", False, str(e)[:60]))

    # 7. Notifications
    try:
        from razor.notifications.dispatch import list_configured
        platform_status = list_configured()
        configured = {k: v for k, v in platform_status.items() if v}
        checks.append(("Notifications", len(configured) > 0, f"{len(configured)} configured"))
    except Exception:
        checks.append(("Notifications", False, "not configured"))

    # Print results
    table = Table(title="Razor Agent Doctor")
    table.add_column("Check", style="cyan")
    table.add_column("Status", justify="center")
    table.add_column("Detail", style="dim")

    all_ok = True
    for name, ok, detail in checks:
        icon = CHECK if ok else CROSS
        if not ok:
            all_ok = False
        table.add_row(name, icon, detail)

    console.print(table)
    if all_ok:
        console.print("\n[green bold]All checks passed. Razor Agent is healthy.[/green bold]")
    else:
        console.print("\n[yellow bold]Some checks failed. Review the issues above.[/yellow bold]")


@main.command()
@click.argument("trace_id")
@click.pass_context
def timeline(ctx, trace_id):
    """Show execution timeline for a trace as a rich table."""
    engine = ctx.obj["engine"]
    events = engine.tracer.get_trace(trace_id)
    if not events:
        console.print(f"[red]No events found for trace: {trace_id}[/red]")
        return

    table = Table(title=f"Execution Timeline — {trace_id[:32]}")
    table.add_column("#", style="dim", width=3)
    table.add_column("Component", style="cyan", width=16)
    table.add_column("Event", style="magenta", width=20)
    table.add_column("Status", width=10)
    table.add_column("Latency", justify="right", width=10)
    table.add_column("Tokens In", justify="right", width=10)
    table.add_column("Tokens Out", justify="right", width=11)
    table.add_column("Time", style="dim", width=20)

    total_latency = 0
    total_in = 0
    total_out = 0

    for idx, ev in enumerate(events, 1):
        status = ev.get("status", "")
        status_color = {"ok": "green", "completed": "green", "failed": "red", "fallback": "yellow", "blocked": "red"}.get(status, "white")
        latency = ev.get("latency_ms", 0) or 0
        tok_in = ev.get("token_in", 0) or 0
        tok_out = ev.get("token_out", 0) or 0
        total_latency += latency
        total_in += tok_in
        total_out += tok_out
        ts = str(ev.get("timestamp", ""))[:19]

        table.add_row(
            str(idx),
            ev.get("component", "-"),
            ev.get("event", "-"),
            f"[{status_color}]{status}[/{status_color}]",
            f"{latency}ms" if latency else "-",
            str(tok_in) if tok_in else "-",
            str(tok_out) if tok_out else "-",
            ts,
        )

    console.print()
    console.print(table)
    console.print(
        f"\n[bold]Total:[/bold] {len(events)} steps, "
        f"{total_latency}ms latency, "
        f"{total_in} tokens in, {total_out} tokens out"
    )


@main.command()
@click.option("--status-filter", default=None, help="Filter by status (active, degraded, candidate, failed)")
@click.pass_context
def skill_gallery(ctx, status_filter):
    """Browse skill lifecycle gallery — skills grouped by status."""
    import sqlite3 as _sqlite3
    from pathlib import Path as _Path

    db_path = _Path("~/.config/razor/procedural.db").expanduser()
    if not db_path.exists():
        console.print("[yellow]No procedural skills database found.[/yellow]")
        return

    with _sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = _sqlite3.Row
        if status_filter:
            rows = conn.execute(
                "SELECT skill_id, title, status, stability_score, success_count, failure_count, "
                "total_uses, last_used FROM skills WHERE status=? ORDER BY stability_score DESC",
                (status_filter,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT skill_id, title, status, stability_score, success_count, failure_count, "
                "total_uses, last_used FROM skills ORDER BY status, stability_score DESC"
            ).fetchall()

    if not rows:
        console.print("[yellow]No skills found.[/yellow]")
        return

    table = Table(title="Skill Gallery")
    table.add_column("ID", style="dim", width=24)
    table.add_column("Title", style="cyan", width=40)
    table.add_column("Status", width=10)
    table.add_column("Stability", justify="right", width=10)
    table.add_column("Success", justify="right", width=8)
    table.add_column("Fail", justify="right", width=6)
    table.add_column("Uses", justify="right", width=6)
    table.add_column("Last Used", style="dim", width=20)

    status_colors = {
        "active": "green", "degraded": "yellow", "candidate": "blue",
        "failed": "red", "inactive": "dim",
    }

    for r in rows:
        s = r["status"] or "unknown"
        color = status_colors.get(s, "white")
        table.add_row(
            (r["skill_id"] or "")[:24],
            (r["title"] or "")[:40],
            f"[{color}]{s}[/{color}]",
            f"{r['stability_score'] or 0:.2f}",
            str(r["success_count"] or 0),
            str(r["failure_count"] or 0),
            str(r["total_uses"] or 0),
            str(r["last_used"] or "-")[:19],
        )

    console.print()
    console.print(table)

    # Summary
    from collections import Counter
    counts = Counter(r["status"] for r in rows)
    summary = " | ".join(f"{status_colors.get(s, 'white')}:{c}" for s, c in counts.items())
    console.print(f"\n[bold]Total: {len(rows)} skills[/bold] ({summary})")


@main.group()
def mcp():
    """MCP (Model Context Protocol) commands."""
    pass


@mcp.command("connect")
@click.argument("name")
@click.argument("command", nargs=-1, required=True)
@click.pass_context
def mcp_connect(ctx, name, command):
    """Connect to an MCP server via stdio."""
    from razor.mcp import MCPClient
    client = MCPClient()
    success = client.connect_stdio(name, list(command))
    if success:
        tools = client.list_tools()
        console.print(f"[green]Connected to MCP server '{name}'[/green]")
        table = Table(title=f"MCP Tools from {name}")
        table.add_column("Tool", style="cyan")
        table.add_column("Description", style="dim")
        for t in tools:
            table.add_row(t.name, t.description[:60])
        console.print(table)
    else:
        console.print(f"[red]Failed to connect to MCP server '{name}'[/red]")


@mcp.command("list")
def mcp_list():
    """List discovered MCP tools."""
    from razor.mcp import MCPClient
    client = MCPClient()
    tools = client.list_tools()
    if not tools:
        console.print("[dim]No MCP tools connected. Use 'razor mcp connect' first.[/dim]")
        return
    table = Table(title="MCP Tools")
    table.add_column("Name", style="cyan")
    table.add_column("Server", style="magenta")
    table.add_column("Description", style="dim")
    for t in tools:
        table.add_row(t.name, t.server_name, t.description[:60])
    console.print(table)


@main.group()
def a2a():
    """A2A (Agent-to-Agent) protocol commands."""
    pass


@a2a.command("discover")
@click.argument("url")
def a2a_discover(url):
    """Discover an A2A agent at the given URL."""
    from razor.a2a import A2AClient
    client = A2AClient()
    card = client.discover(url)
    if card:
        console.print(Panel(
            f"[bold]{card.name}[/bold]\n"
            f"{card.description}\n"
            f"Version: {card.version}\n"
            f"Skills: {len(card.skills)}\n"
            f"Capabilities: {card.capabilities}",
            title="A2A Agent Card",
            border_style="cyan",
        ))
    else:
        console.print(f"[red]No A2A agent found at {url}[/red]")


@a2a.command("send")
@click.argument("url")
@click.argument("message")
def a2a_send(url, message):
    """Send a task to a remote A2A agent."""
    from razor.a2a import A2AClient
    client = A2AClient()
    with console.status("[cyan]Sending task to remote agent...[/cyan]"):
        task = client.send_task(url, message)
    if task:
        status_color = {"completed": "green", "failed": "red", "working": "yellow"}.get(task.status, "white")
        console.print(Panel(
            f"[bold]Task ID:[/bold] {task.task_id}\n"
            f"[bold]Status:[/bold] [{status_color}]{task.status}[/{status_color}]\n"
            f"[bold]Artifacts:[/bold] {len(task.artifacts)}",
            title="A2A Task Result",
            border_style=status_color,
        ))
    else:
        console.print("[red]Failed to send task[/red]")


@main.group()
def market():
    """Skill marketplace commands."""
    pass


@market.command("list")
@click.option("--limit", "-n", default=20, help="Max results")
def market_list(limit):
    """List all marketplace skills."""
    from razor.skills.marketplace import SkillMarketplace
    mp = SkillMarketplace()
    entries = mp.list_all(limit=limit)
    if not entries:
        console.print("[dim]Marketplace is empty. Publish a skill first.[/dim]")
        return
    table = Table(title="Skill Marketplace")
    table.add_column("ID", style="dim")
    table.add_column("Name", style="cyan")
    table.add_column("Author", style="magenta")
    table.add_column("Version", style="green")
    table.add_column("Downloads", style="yellow")
    table.add_column("Rating", style="blue")
    for e in entries:
        stars = "\u2605" * int(e.rating) + "\u2606" * (5 - int(e.rating))
        table.add_row(e.skill_id[:20], e.name[:30], e.author, e.version, str(e.downloads), stars)
    console.print(table)
    stats = mp.stats()
    console.print(f"\n[bold]{stats['total_skills']} skills | {stats['total_downloads']} downloads | avg {stats['average_rating']}\u2605[/bold]")


@market.command("search")
@click.argument("query")
def market_search(query):
    """Search marketplace for skills."""
    from razor.skills.marketplace import SkillMarketplace
    mp = SkillMarketplace()
    results = mp.search(query)
    if not results:
        console.print(f"[dim]No skills found for '{query}'[/dim]")
        return
    for r in results:
        console.print(f"  [cyan]{r.name}[/cyan] by {r.author} — {r.description[:60]}")


@market.command("export")
@click.argument("skill_id")
@click.option("--author", default="razor-dev")
@click.option("--output", "-o", type=click.Path())
def market_export(skill_id, author, output):
    """Export a skill to a JSON bundle."""
    from razor.skills.marketplace import SkillMarketplace
    mp = SkillMarketplace()
    bundle = mp.get(skill_id)
    if not bundle:
        console.print(f"[red]Skill '{skill_id}' not found[/red]")
        return
    json_str = mp.to_json(bundle)
    if output:
        Path(output).write_text(json_str)
        console.print(f"[green]Exported to {output}[/green]")
    else:
        console.print(json_str)


@market.command("stats")
def market_stats():
    """Show marketplace statistics."""
    from razor.skills.marketplace import SkillMarketplace
    mp = SkillMarketplace()
    stats = mp.stats()
    console.print(Panel(
        f"[bold]Total Skills:[/bold] {stats['total_skills']}\n"
        f"[bold]Total Downloads:[/bold] {stats['total_downloads']}\n"
        f"[bold]Average Rating:[/bold] {stats['average_rating']}\u2605",
        title="Marketplace Stats",
        border_style="green",
    ))


@main.command()
@click.argument("task")
@click.pass_context
def predict(ctx, task):
    """Predict task cost before execution."""
    from razor.cost.predictor import CostPredictor
    predictor = CostPredictor()
    estimate = predictor.predict(task)
    savings_pct = (estimate.savings_vs_premium / max(0.001, estimate.estimated_cost_usd + estimate.savings_vs_premium)) * 100
    body = (
        f"[bold]Task:[/bold] {task[:80]}\n"
        f"[bold]Est. Input Tokens:[/bold] {estimate.estimated_input_tokens}\n"
        f"[bold]Est. Output Tokens:[/bold] {estimate.estimated_output_tokens}\n"
        f"[bold]Est. Cost:[/bold] ${estimate.estimated_cost_usd:.6f}\n"
        f"[bold]Est. Latency:[/bold] {estimate.estimated_latency_ms:.0f}ms\n"
        f"[bold]Confidence:[/bold] {estimate.confidence:.0%}\n"
        f"[bold]Based on:[/bold] {estimate.based_on_runs} similar runs\n"
        f"[bold]Recommended Mode:[/bold] {estimate.recommended_mode}\n"
        f"[bold]Recommended Provider:[/bold] {estimate.recommended_provider}\n"
        f"[bold]Savings vs Premium:[/bold] ${estimate.savings_vs_premium:.6f} ({savings_pct:.0f}%)"
    )
    console.print()
    console.print(Panel(body, title="Cost Prediction", border_style="yellow"))


@main.command()
@click.pass_context
def watch(ctx):
    """Start file watcher for hot-reload of skills and plugins."""
    from razor.plugins.watcher import SkillReloader
    engine_obj = ctx.obj["engine"]
    reloader = SkillReloader(engine_obj.skill_loader)
    reloader.start()
    console.print("[green]File watcher started. Monitoring skill directories...[/green]")
    console.print("[dim]Press Ctrl+C to stop[/dim]")
    try:
        while True:
            import time as _t
            _t.sleep(1)
            status = reloader.status()
            if status["recent_events"] > 0:
                console.print(f"[cyan]Reloaded {status['reload_count']} times ({status['recent_events']} events)[/cyan]")
    except KeyboardInterrupt:
        reloader.stop()
        console.print("[yellow]File watcher stopped.[/yellow]")


# ── Persona Commands ──

@main.group()
def persona():
    """Manage Razor agent persona (identity, tone, rules)."""
    pass


@persona.command("show")
@click.option("--format", "fmt", type=click.Choice(["text", "json"]), default="text")
@click.pass_context
def persona_show(ctx, fmt):
    """Show current persona configuration."""
    from razor.persona import load_persona, default_identity
    import json as _json

    # Try loading from config dir, fall back to default
    config_dir = Path.home() / ".razor"
    identity = load_persona(config_dir) if config_dir.exists() else default_identity()

    if fmt == "json":
        console.print(_json.dumps(identity.describe(), indent=2))
        return

    console.print(Panel(
        f"[bold]{identity.name}[/bold] — {identity.tagline}\n\n"
        f"[bold]Version:[/bold] {identity.version}\n"
        f"[bold]Tone:[/bold] {identity.tone} | [bold]Language:[/bold] {identity.language} | [bold]Formality:[/bold] {identity.formality}\n"
        f"[bold]Traits:[/bold] {', '.join(identity.traits)}\n\n"
        f"[bold]Rules:[/bold]\n" + "\n".join(f"  • {r}" for r in identity.rules) + "\n\n"
        f"[bold]Expertise:[/bold] {', '.join(identity.support_topics)}",
        title="Razor Persona",
        border_style="cyan",
    ))


@persona.command("init")
@click.option("--name", prompt="Agent name", default="Razor", help="Agent name")
@click.option("--tone", prompt="Tone", default="direct",
              type=click.Choice(["direct", "friendly", "professional", "casual", "technical"]),
              help="Communication tone")
@click.option("--language", prompt="Language", default="en", help="Primary language code")
@click.option("--dir", "output_dir", type=click.Path(), default=None, help="Output directory")
@click.pass_context
def persona_init(ctx, name, tone, language, output_dir):
    """Initialize a custom persona configuration."""
    from razor.persona import Identity, save_persona, default_identity

    base = default_identity()
    custom = Identity(
        name=name,
        tagline=base.tagline,
        version=base.version,
        tone=tone,
        language=language,
        formality=base.formality,
        traits=base.traits,
        rules=base.rules,
        support_topics=base.support_topics,
    )

    out = Path(output_dir) if output_dir else Path.home() / ".razor"
    out.mkdir(parents=True, exist_ok=True)
    saved = save_persona(custom, out)
    console.print(f"[green]Persona saved to {saved}[/green]")
    console.print(f"Name: [bold]{name}[/bold] | Tone: {tone} | Language: {language}")


@persona.command("set")
@click.argument("key")
@click.argument("value")
@click.pass_context
def persona_set(ctx, key, value):
    """Set a persona field (name, tone, language, formality)."""
    from razor.persona import load_persona, save_persona, default_identity
    import json as _json

    config_dir = Path.home() / ".razor"
    config_dir.mkdir(parents=True, exist_ok=True)
    persona_file = config_dir / "persona.json"

    identity = load_persona(config_dir) if persona_file.exists() else default_identity()

    # Allowlist: only settable fields (no internal metadata)
    _ALLOWED_FIELDS = {
        "name", "tagline", "version", "tone", "language", "formality",
        "traits", "rules", "support_topics",
    }
    if key not in _ALLOWED_FIELDS:
        console.print(f"[red]Unknown field: {key}[/red]")
        console.print(f"Available: {', '.join(sorted(_ALLOWED_FIELDS))}")
        return

    # Type coercion based on current field type
    current = getattr(identity, key)
    if isinstance(current, list):
        value = [v.strip() for v in value.split(",")]
    elif isinstance(current, int):
        try:
            value = int(value)
        except ValueError:
            console.print(f"[red]Field '{key}' requires an integer value, got: {value}[/red]")
            return
    elif isinstance(current, float):
        try:
            value = float(value)
        except ValueError:
            console.print(f"[red]Field '{key}' requires a numeric value, got: {value}[/red]")
            return

    setattr(identity, key, value)
    save_persona(identity, config_dir)
    console.print(f"[green]Set {key} = {value}[/green]")
    console.print(f"[yellow]Restart gateway to apply changes.[/yellow]")


# ── Gateway Commands ──

@main.group()
def gateway():
    """Manage messaging gateway (Telegram, Discord, etc.)."""
    pass


@gateway.command("status")
@click.pass_context
def gateway_status(ctx):
    """Show gateway status and connected platforms."""
    from razor.gateway import ConversationManager

    console.print(Panel(
        "[bold]Gateway Status[/bold]\n\n"
        "No gateway running. Use [bold]razor gateway run[/bold] to start.\n\n"
        "Supported platforms:\n"
        "  • [cyan]telegram[/cyan] — Telegram Bot API (polling)\n"
        "  • [cyan]discord[/cyan] — Discord Bot API (HTTP)\n\n"
        "Config: Set platform tokens in environment or ~/.razor/gateway.yaml",
        title="Gateway",
        border_style="blue",
    ))


@gateway.command("run")
@click.option("--platform", "-p", type=click.Choice(["telegram", "discord", "all"]), default="all",
              help="Platform to start")
@click.option("--config", "config_path", type=click.Path(exists=True), default=None,
              help="Gateway config file (YAML/JSON)")
@click.pass_context
def gateway_run(ctx, platform, config_path):
    """Start the messaging gateway."""
    import os
    from razor.gateway.runner import GatewayRunner
    from razor.gateway.conversation import ConversationManager
    from razor.persona import load_persona, default_identity

    # Load persona
    config_dir = Path.home() / ".razor"
    identity = load_persona(config_dir) if config_dir.exists() else default_identity()

    # Load gateway config
    gateway_config = _load_gateway_config(config_path)

    # Create runner
    runner = GatewayRunner(
        engine=ctx.obj.get("engine"),
        identity=identity,
        conversation_manager=ConversationManager(),
    )

    # Register platforms
    platforms_added = 0

    if platform in ("telegram", "all"):
        token = gateway_config.get("telegram", {}).get("bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN")
        if token:
            from razor.gateway.platforms.telegram import TelegramPlatform
            tg_config = gateway_config.get("telegram", {})
            tg_config["bot_token"] = token
            runner.register_platform(TelegramPlatform(tg_config))
            platforms_added += 1
            console.print(f"[green]Telegram: configured[/green]")
        else:
            console.print("[yellow]Telegram: no bot_token (set TELEGRAM_BOT_TOKEN or gateway.yaml)[/yellow]")

    if platform in ("discord", "all"):
        token = gateway_config.get("discord", {}).get("bot_token") or os.environ.get("DISCORD_BOT_TOKEN")
        if token:
            from razor.gateway.platforms.discord import DiscordPlatform
            dc_config = gateway_config.get("discord", {})
            dc_config["bot_token"] = token
            runner.register_platform(DiscordPlatform(dc_config))
            platforms_added += 1
            console.print(f"[green]Discord: configured[/green]")
        else:
            console.print("[yellow]Discord: no bot_token (set DISCORD_BOT_TOKEN or gateway.yaml)[/yellow]")

    if platforms_added == 0:
        console.print("[red]No platforms configured. Set tokens in env or gateway.yaml[/red]")
        console.print("\n[dim]Example:\n  export TELEGRAM_BOT_TOKEN=your_token\n  razor gateway run -p telegram[/dim]")
        return

    # Wire executor to engine if available
    engine_obj = ctx.obj.get("engine")
    if engine_obj:
        def _execute(user_input: str, system_prompt: str, context: dict) -> str:
            session_id = context.get("session_id")
            enriched_input = (
                user_input
                + "\n\n--- Gateway Context ---\n"
                + "system_prompt:\n"
                + system_prompt
                + "\n\nconversation_history:\n"
                + json.dumps(context.get("history", []), ensure_ascii=False)
                + "\n--- End Gateway Context ---"
            )
            envelope = TaskEnvelope(
                user_input=enriched_input,
                source="gateway:" + str(context.get("platform", "unknown")),
                constraints={"forced_mode": "hybrid"},
                metadata={
                    "tenant_id": str(context.get("user_id") or "gateway"),
                    "gateway": True,
                    "platform": context.get("platform"),
                    "user_id": context.get("user_id"),
                    "username": context.get("username"),
                },
                session_id=session_id,
            )
            result = engine_obj.run(envelope)
            return result.summary or str(result)
        runner.set_executor(_execute)
        console.print("[green]Engine wired — full execution pipeline active[/green]")
    else:
        console.print("[yellow]No engine — running in echo mode[/yellow]")

    console.print(f"\n[bold cyan]Starting gateway with {identity.name} persona...[/bold cyan]")
    console.print("[dim]Press Ctrl+C to stop[/dim]\n")

    try:
        runner.start(blocking=True)
    except KeyboardInterrupt:
        runner.stop()
        console.print("\n[yellow]Gateway stopped.[/yellow]")


@gateway.command("platforms")
def gateway_platforms():
    """List supported messaging platforms."""
    table = Table(title="Supported Platforms")
    table.add_column("Platform", style="cyan")
    table.add_column("Auth", style="green")
    table.add_column("Mode", style="yellow")
    table.add_column("Status", style="white")

    table.add_row("Telegram", "TELEGRAM_BOT_TOKEN", "Polling", "✅ Ready")
    table.add_row("Discord", "DISCORD_BOT_TOKEN + poll_channels", "HTTP channel poll", "✅ Ready")
    table.add_row("Slack", "SLACK_BOT_TOKEN", "Socket/Webhook", "🔜 Planned")
    table.add_row("WhatsApp", "WHATSAPP_API_TOKEN", "Cloud API", "🔜 Planned")

    console.print(table)


def _load_gateway_config(path: str | None) -> dict:
    """Load gateway configuration from YAML/JSON file.

    Expands ${ENV_VAR} placeholders recursively so secrets can stay out of disk
    while still being referenced from gateway.yaml.
    """
    import json as _json
    import os
    import re

    env_ref = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")

    def _expand(value):
        if isinstance(value, str):
            match = env_ref.match(value.strip())
            if match:
                return os.environ.get(match.group(1)) or None
            return value
        if isinstance(value, dict):
            return {k: _expand(v) for k, v in value.items()}
        if isinstance(value, list):
            return [_expand(v) for v in value]
        return value

    if path:
        p = Path(path)
    else:
        # Try default locations
        for name in ("gateway.yaml", "gateway.yml", "gateway.json"):
            p = Path.home() / ".razor" / name
            if p.exists():
                break
        else:
            return {}

    if not p.exists():
        return {}

    try:
        try:
            from dotenv import load_dotenv
            load_dotenv(p.parent / ".env")
        except Exception:
            pass

        text = p.read_text(encoding="utf-8")
        if p.suffix in (".yaml", ".yml"):
            try:
                import yaml
                loaded = yaml.safe_load(text) or {}
            except ImportError:
                return {}
        else:
            loaded = _json.loads(text)
        expanded = _expand(loaded)
        return expanded if isinstance(expanded, dict) else {}
    except Exception as e:
        console.print(f"[yellow]Warning: Failed to load gateway config from {p}: {e}[/yellow]")
        return {}


if __name__ == "__main__":
    main()
