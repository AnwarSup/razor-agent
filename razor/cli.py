"""Razor Agent CLI — provider-agnostic execution runtime."""

from __future__ import annotations

import sys
import json
import html
import shutil
from pathlib import Path
from importlib import resources
from typing import Any

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from razor import __version__
from razor.config import RazorConfig, DEFAULT_CONFIG_PATH
from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope
from razor.providers.llm.mimo import MiMoProvider
from razor.providers.llm.openai import OpenAIProvider
from razor.security.secrets import secret_path, read_secret, delete_secret, mask_secret, write_secret
from razor.providers.factory import ProviderFactory

console = Console()

TEMPLATE_NAMES = ("web-scraper", "code-reviewer", "data-analysis", "content-gen", "blank")


def _template_root(name: str) -> Path:
    return resources.files("razor.templates").joinpath(name)


def _list_templates() -> list[str]:
    root = resources.files("razor.templates")
    return sorted(
        entry.name for entry in root.iterdir() if entry.is_dir() and entry.name in TEMPLATE_NAMES
    )


def _copy_template_tree(template_name: str, project_dir: Path) -> None:
    src = _template_root(template_name)
    if not src.is_dir():
        raise click.ClickException(f"Template '{template_name}' not found")

    for entry in src.rglob("*"):
        rel = entry.relative_to(src)
        target = project_dir / rel
        if entry.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with resources.as_file(entry) as source_path:
            shutil.copyfile(source_path, target)


def _materialize_init_project(project_dir: Path, template_name: str) -> None:
    project_dir.mkdir(parents=True, exist_ok=False)
    _copy_template_tree(template_name, project_dir)


@click.group(invoke_without_command=True)
@click.option("--config", "-c", type=click.Path(), help="Path to config file")
@click.option("--debug", is_flag=True, help="Enable debug mode")
@click.version_option(version=__version__, prog_name="razor")
@click.pass_context
def main(ctx, config, debug):
    """Razor Agent — Provider-agnostic autonomous execution runtime."""
    ctx.ensure_object(dict)
    cfg = RazorConfig.from_file(config) if config else RazorConfig.from_file(DEFAULT_CONFIG_PATH)
    if debug:
        cfg.debug = True
    ctx.obj["config"] = cfg
    ctx.obj["config_path"] = Path(config).expanduser() if config else DEFAULT_CONFIG_PATH
    ctx.obj["engine"] = ExecutionEngine(config=cfg)

    engine = ctx.obj["engine"]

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


@main.group()
def skills():
    """Procedural skills commands."""
    pass


@skills.command(name="list")
@click.pass_context
def skills_list(ctx):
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


_SORT_CHOICES = ["stability_score", "success_count", "usage_count", "rating", "created_at", "total_saved_tokens", "total_saved_cost_usd"]


@skills.command(name="gallery")
@click.option("--sort", default="stability_score", type=click.Choice(_SORT_CHOICES), help="Sort field")
@click.option("--order", default="desc", type=click.Choice(["asc", "desc"]), help="Sort order")
@click.option("--status", default=None, type=click.Choice(["active", "candidate", "degraded", "failed"]), help="Filter by status")
@click.option("--tag", default=None, help="Filter by tag")
@click.option("--author", default=None, help="Filter by author")
@click.option("--min-rating", default=None, type=float, help="Minimum rating")
@click.option("--json", "as_json", is_flag=True, help="Output raw JSON")
@click.pass_context
def skills_gallery(ctx, sort, order, status, tag, author, min_rating, as_json):
    """Enriched skill gallery with sort/filter."""
    engine = ctx.obj["engine"]
    registry = engine.skill_registry

    items = registry.list_all(status=status)
    filtered = []
    for sk in items:
        if tag and tag not in sk.get("tags", []):
            continue
        if author and sk.get("author") != author:
            continue
        if min_rating is not None and (sk.get("rating", 0.0) or 0.0) < min_rating:
            continue
        filtered.append(sk)

    reverse = order == "desc"

    def _sort_val(sk):
        v = sk.get(sort, 0)
        return v if isinstance(v, (int, float)) else (v or "" if not reverse else "~~~")
    filtered.sort(key=_sort_val, reverse=reverse)

    if as_json:
        import sys
        sys.stdout.write(json.dumps({"count": len(filtered), "items": filtered}, indent=2) + "\n")
        return

    table = Table(title=f"Skill Gallery ({len(filtered)})")
    table.add_column("ID", style="dim", width=20)
    table.add_column("Title", style="cyan", width=30)
    table.add_column("Status", style="magenta", width=10)
    table.add_column("Stability", style="green", justify="right")
    table.add_column("Uses", style="yellow", justify="right")
    table.add_column("Tokens Saved", style="blue", justify="right")
    table.add_column("Cost Saved", style="red", justify="right")
    table.add_column("Rating", style="white", justify="right")
    table.add_column("Tags", style="dim", width=20)
    for sk in filtered:
        tags_str = ", ".join(sk.get("tags", [])) if sk.get("tags") else "-"
        table.add_row(
            (sk.get("skill_id") or "")[:20],
            (sk.get("title") or "")[:30],
            (sk.get("status") or "-")[:10],
            f"{sk.get('stability_score', 0.0):.2f}",
            str(sk.get("usage_count", 0)),
            f"{sk.get('total_saved_tokens', 0):,}",
            f"${sk.get('total_saved_cost_usd', 0.0):.4f}",
            f"{sk.get('rating', 0.0):.1f}" if sk.get("rating") else "-",
            tags_str[:20],
        )
    console.print()
    console.print(table)
    console.print(f"[dim]Sorted by {sort} ({order})[/dim]")


@main.command()
@click.option("--output", "-o", required=True, type=click.Path(), help="Output HTML file path")
@click.pass_context
def export_gallery(ctx, output):
    """Export skill gallery as dark static HTML with Chart.js."""
    engine = ctx.obj["engine"]
    registry = engine.skill_registry
    all_skills = registry.list_all()

    skills_data = []
    for sk in all_skills:
        skills_data.append({
            "skill_id": sk.get("skill_id", ""),
            "title": html.escape(sk.get("title") or ""),
            "description": html.escape(sk.get("description") or ""),
            "status": sk.get("status", "candidate"),
            "stability_score": sk.get("stability_score", 0.0),
            "success_count": sk.get("success_count", 0),
            "failure_count": sk.get("failure_count", 0),
            "usage_count": sk.get("usage_count", 0),
            "total_tokens_saved": sk.get("total_saved_tokens", 0),
            "total_cost_saved_usd": sk.get("total_saved_cost_usd", 0.0),
            "rating": sk.get("rating", 0.0),
            "author": html.escape(sk.get("author") or "system"),
            "tags": [html.escape(t) for t in (sk.get("tags") or [])],
            "created_at": sk.get("created_at") or "",
            "last_used": sk.get("last_used") or "",
        })

    status_counts = {"active": 0, "candidate": 0, "degraded": 0, "failed": 0}
    for sk in all_skills:
        st = sk.get("status", "candidate")
        if st in status_counts:
            status_counts[st] += 1

    skills_json = json.dumps(skills_data)
    total_tokens = sum(s.get("total_tokens_saved", 0) for s in skills_data)
    total_cost = sum(s.get("total_cost_saved_usd", 0.0) for s in skills_data)
    total_uses = sum(s.get("usage_count", 0) for s in skills_data)

    html_content = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Razor Skill Gallery</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
  :root {{
    --bg: #0d1117; --card-bg: #161b22; --border: #30363d; --text: #e6edf3;
    --accent: #58a6ff; --green: #3fb950; --yellow: #d29922; --red: #f85149;
    --purple: #bc8cff; --muted: #8b949e;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;
    background: var(--bg); color: var(--text); padding: 2rem; }}
  h1 {{ font-size: 1.75rem; margin-bottom: 0.25rem; color: var(--accent); }}
  .subtitle {{ color: var(--muted); margin-bottom: 2rem; }}
  .stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
    gap: 1rem; margin-bottom: 2rem; }}
  .stat-card {{ background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px;
    padding: 1rem; text-align: center; }}
  .stat-val {{ font-size: 1.75rem; font-weight: 700; color: var(--accent); }}
  .stat-label {{ font-size: 0.8rem; color: var(--muted); margin-top: 0.25rem; }}
  .charts {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; margin-bottom: 2rem; }}
  .chart-card {{ background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px;
    padding: 1rem; }}
  .chart-card h3 {{ font-size: 0.9rem; color: var(--muted); margin-bottom: 0.75rem; }}
  .skills-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 1rem; }}
  .skill-card {{ background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px;
    padding: 1rem; transition: border-color 0.2s; }}
  .skill-card:hover {{ border-color: var(--accent); }}
  .skill-header {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 0.5rem; }}
  .skill-title {{ font-weight: 600; color: var(--text); font-size: 1rem; }}
  .skill-id {{ font-size: 0.7rem; color: var(--muted); font-family: monospace; margin-top: 0.25rem; }}
  .skill-status {{ font-size: 0.75rem; padding: 0.15rem 0.5rem; border-radius: 12px; font-weight: 600; }}
  .skill-status.active {{ background: rgba(63,185,80,0.15); color: var(--green); }}
  .skill-status.candidate {{ background: rgba(210,153,34,0.15); color: var(--yellow); }}
  .skill-status.degraded {{ background: rgba(248,81,73,0.15); color: var(--red); }}
  .skill-status.failed {{ background: rgba(188,140,255,0.15); color: var(--purple); }}
  .skill-desc {{ font-size: 0.85rem; color: var(--muted); margin: 0.5rem 0; line-height: 1.4; }}
  .skill-meta {{ display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.75rem; }}
  .skill-badge {{ background: rgba(88,166,255,0.1); border: 1px solid rgba(88,166,255,0.3);
    color: var(--accent); font-size: 0.7rem; padding: 0.15rem 0.5rem; border-radius: 12px; }}
  .skill-stats {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.5rem; margin-top: 0.75rem; }}
  .skill-stat {{ text-align: center; }}
  .skill-stat-val {{ font-size: 0.95rem; font-weight: 600; }}
  .skill-stat-lbl {{ font-size: 0.65rem; color: var(--muted); }}
  @media (max-width: 768px) {{ .charts {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<h1>Razor Skill Gallery</h1>
<p class="subtitle">{len(all_skills)} skills — generated by Razor Agent</p>

<div class="stats-grid">
  <div class="stat-card"><div class="stat-val">{len(all_skills)}</div><div class="stat-label">Total Skills</div></div>
  <div class="stat-card"><div class="stat-val" style="color:var(--green)">{status_counts["active"]}</div><div class="stat-label">Active</div></div>
  <div class="stat-card"><div class="stat-val" style="color:var(--yellow)">{status_counts["candidate"]}</div><div class="stat-label">Candidates</div></div>
  <div class="stat-card"><div class="stat-val" style="color:var(--red)">{status_counts["degraded"] + status_counts["failed"]}</div><div class="stat-label">Degraded/Failed</div></div>
  <div class="stat-card"><div class="stat-val">{total_uses:,}</div><div class="stat-label">Total Uses</div></div>
  <div class="stat-card"><div class="stat-val" style="color:var(--green)">{total_tokens:,}</div><div class="stat-label">Tokens Saved</div></div>
  <div class="stat-card"><div class="stat-val" style="color:var(--green)">${total_cost:.4f}</div><div class="stat-label">Cost Saved</div></div>
</div>

<div class="charts">
  <div class="chart-card"><h3>Skills by Status</h3><canvas id="statusChart"></canvas></div>
  <div class="chart-card"><h3>Top 10 by Usage Count</h3><canvas id="usageChart"></canvas></div>
</div>

<div class="skills-grid">
"""
    for sk in skills_data:
        tags_html = "".join(f'<span class="skill-badge">{t}</span>' for t in sk["tags"])
        stability = sk["stability_score"]
        stability_color = "var(--green)" if stability >= 0.7 else ("var(--yellow)" if stability >= 0.4 else "var(--red)")
        html_content += f"""
  <div class="skill-card">
    <div class="skill-header">
      <div>
        <div class="skill-title">{sk["title"]}</div>
        <div class="skill-id">{sk["skill_id"][:20]}</div>
      </div>
      <span class="skill-status {sk['status']}">{sk['status']}</span>
    </div>
    <div class="skill-desc">{sk["description"] or "No description"}</div>
    <div class="skill-meta">{tags_html}</div>
    <div class="skill-stats">
      <div class="skill-stat">
        <div class="skill-stat-val" style="color:{stability_color}">{stability:.2f}</div>
        <div class="skill-stat-lbl">Stability</div>
      </div>
      <div class="skill-stat">
        <div class="skill-stat-val">{sk["usage_count"]}</div>
        <div class="skill-stat-lbl">Uses</div>
      </div>
      <div class="skill-stat">
        <div class="skill-stat-val">{sk["rating"]:.1f}</div>
        <div class="skill-stat-lbl">Rating</div>
      </div>
    </div>
  </div>
"""

    html_content += f"""
</div>

<script>
const skillsData = {skills_json};

new Chart(document.getElementById('statusChart'), {{
  type: 'doughnut',
  data: {{
    labels: ['Active', 'Candidate', 'Degraded', 'Failed'],
    datasets: [{{
      data: [{status_counts['active']}, {status_counts['candidate']}, {status_counts['degraded']}, {status_counts['failed']}],
      backgroundColor: ['#3fb950','#d29922','#f85149','#bc8cff'],
      borderWidth: 0,
    }}]
  }},
  options: {{ responsive: true, plugins: {{ legend: {{ position: 'bottom', labels: {{ color: '#8b949e', font: {{ size: 12 }} }} }} }} }}
}});

const top10 = [...skillsData].sort((a,b) => (b.usage_count||0) - (a.usage_count||0)).slice(0, 10);
new Chart(document.getElementById('usageChart'), {{
  type: 'bar',
  data: {{
    labels: top10.map(s => s.title.substring(0, 20)),
    datasets: [{{
      label: 'Usage Count',
      data: top10.map(s => s.usage_count||0),
      backgroundColor: '#58a6ff',
    }}]
  }},
  options: {{ responsive: true, indexAxis: 'y', plugins: {{ legend: {{ display: false }} }}, scales: {{ x: {{ ticks: {{ color: '#8b949e' }}, grid: {{ color: '#30363d' }} }}, y: {{ ticks: {{ color: '#e6edf3', font: {{ size: 11 }} }}, grid: {{ display: false }} }} }}
}});
</script>
</body>
</html>
"""

    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(html_content, encoding="utf-8")
    console.print(f"[green]Exported skill gallery to[/green] {output}")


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
@click.pass_context
def savings(ctx):
    """Show aggregated RazorCut / RazorDelta savings."""
    engine = ctx.obj["engine"]
    metrics = engine.telemetry.get()

    body = (
        f"[bold]Total Runs:[/bold] {metrics['tasks_total']}\n"
        f"[bold]Tokens:[/bold] in={metrics['tokens_input_total']}, out={metrics['tokens_output_total']}, saved={metrics['tokens_saved_total']}\n"
        f"[bold]Cost:[/bold] ${metrics['cost_usd_total']:.4f} total, ${metrics['cost_saved_usd_total']:.4f} saved\n"
        f"[bold]Delta Reuse:[/bold] {metrics['delta_reuse_total']} traces\n"
        f"[bold]Mode Breakdown:[/bold] procedural={metrics['tasks_procedural']}, hybrid={metrics['tasks_hybrid']}, agentic={metrics['tasks_agentic']}\n"
        f"[bold]Policy Denials:[/bold] {metrics['policy_denials']}\n"
        f"[bold]Skills Promoted:[/bold] {metrics['skills_promoted']}"
    )
    console.print()
    console.print(Panel(body, title="Razor Savings", border_style="green"))


@main.command()
@click.option("--period", type=click.Choice(["all", "24h", "7d", "30d"]), default="all", show_default=True)
@click.option("--format", "fmt", type=click.Choice(["text", "json"]), default="text", show_default=True)
@click.pass_context
def insights(ctx, period, fmt):
    """Show cost insights with breakdown by provider, mode, and top tasks."""
    engine = ctx.obj["engine"]
    data = engine.telemetry.insights(period=period)

    if fmt == "json":
        console.print(json.dumps(data, indent=2))
        return

    # Text / rich table output
    summary = data["savings_summary"]
    body = (
        f"[bold]Period:[/bold] {data['period']}\n"
        f"[bold]Total Runs:[/bold] {summary['total_runs']}\n"
        f"[bold]Tokens:[/bold] in={summary['tokens_input_total']}, out={summary['tokens_output_total']}, saved={summary['tokens_saved_total']}\n"
        f"[bold]Cost:[/bold] ${summary['cost_usd_total']:.4f} total, ${summary['cost_saved_usd_total']:.4f} saved\n"
        f"[bold]Gross Cost (no savings):[/bold] ${summary['gross_cost_without_savings_usd']:.4f}\n"
        f"[bold]Savings Rate:[/bold] {summary['savings_rate']:.2%}\n"
    )
    console.print()
    console.print(Panel(body, title="Cost Insights", border_style="green"))

    # Efficiency
    eff = data["efficiency_metrics"]
    eff_body = (
        f"[bold]Avg Cost/Run:[/bold] ${eff['avg_cost_per_run_usd']:.4f}\n"
        f"[bold]Avg Tokens/Run:[/bold] {eff['avg_tokens_per_run']:.0f}\n"
        f"[bold]Cost/1K Tokens:[/bold] ${eff['cost_per_1k_tokens_usd']:.4f}\n"
        f"[bold]Token Savings Rate:[/bold] {eff['token_savings_rate']:.2%}\n"
        f"[bold]Successful Runs:[/bold] {eff['successful_runs']} | "
        f"[bold]Failed:[/bold] {eff['failed_runs']} | "
        f"[bold]Blocked:[/bold] {eff['blocked_runs']}\n"
        f"[bold]Delta Reuse:[/bold] {eff['delta_reuse_total']}\n"
        f"[bold]Avg Latency:[/bold] {eff['avg_latency_ms']:.0f}ms"
    )
    console.print(Panel(eff_body, title="Efficiency", border_style="blue"))

    def _table(title, rows, cols):
        t = Table(title=title)
        for label, _key, style in cols:
            t.add_column(label, style=style)
        for row in rows:
            t.add_row(*[str(row.get(key, "")) for _label, key, _style in cols])
        console.print(t)

    # Provider breakdown
    prov = data["breakdown_by_provider"]
    if prov:
        _table(
            "Breakdown by Provider",
            [{"name": k, **v} for k, v in prov.items()],
            [
                ("Provider", "name", "cyan"),
                ("Runs", "runs", "yellow"),
                ("Tokens", "tokens", "white"),
                ("Tokens Saved", "tokens_saved", "green"),
                ("Cost USD", "cost_usd", "red"),
                ("Cost Saved USD", "cost_saved_usd", "green"),
            ],
        )

    # Mode breakdown
    mode = data["breakdown_by_mode"]
    if mode:
        _table(
            "Breakdown by Mode",
            [{"name": k, **v} for k, v in mode.items()],
            [
                ("Mode", "name", "magenta"),
                ("Runs", "runs", "yellow"),
                ("Tokens", "tokens", "white"),
                ("Tokens Saved", "tokens_saved", "green"),
                ("Cost USD", "cost_usd", "red"),
                ("Cost Saved USD", "cost_saved_usd", "green"),
            ],
        )

    # Top tasks
    top = data["top_tasks"]
    if top:
        _table(
            "Top Tasks by Savings",
            top,
            [
                ("Task", "task", "cyan"),
                ("Runs", "runs", "yellow"),
                ("Tokens", "tokens", "white"),
                ("Tokens Saved", "tokens_saved", "green"),
                ("Cost USD", "cost_usd", "red"),
                ("Cost Saved USD", "cost_saved_usd", "green"),
            ],
        )

    # Recommendations
    recommendations = data.get("recommendations", [])
    if recommendations:
        console.print()
        rec_table = Table(title="Recommendations")
        rec_table.add_column("Severity", style="red", width=8)
        rec_table.add_column("Category", style="cyan", width=14)
        rec_table.add_column("Title", style="white")
        rec_table.add_column("Potential", style="green", justify="right")
        for rec in recommendations:
            sev_color = {"high": "red", "medium": "yellow", "low": "green"}.get(rec.get("severity", ""), "white")
            pot = rec.get("potential_saving_usd", 0.0)
            rec_table.add_row(
                f"[{sev_color}]{rec['severity']}[/{sev_color}]",
                rec.get("category", ""),
                rec.get("title", "")[:50],
                f"${pot:.4f}" if pot else "-",
            )
        console.print(rec_table)
        console.print("[dim]Use 'razor run' with --mode=procedural to reduce agentic overhead.[/dim]")


@main.group()
def runs():
    """Trace and observability commands."""
    pass


@runs.command(name="timeline")
@click.argument("trace_id")
@click.pass_context
def runs_timeline(ctx, trace_id):
    """Show ordered execution timeline for a trace."""
    engine = ctx.obj["engine"]
    steps = engine.replay.timeline(trace_id)

    if not steps:
        console.print("[yellow]No timeline found for this trace_id.[/yellow]")
        return

    table = Table(title=f"RazorTimeline — {trace_id}", show_lines=True)
    table.add_column("#", style="cyan", width=3)
    table.add_column("Component", style="bold")
    table.add_column("Event", style="white")
    table.add_column("Status", style="green")
    table.add_column("Latency", justify="right")

    for idx, step in enumerate(steps, 1):
        latency = step.metadata.get("latency_ms", "-") if step.metadata else "-"
        status_color = "green" if step.status == "success" else ("red" if step.status == "error" else "yellow")
        table.add_row(
            str(idx),
            step.component or "-",
            step.event or "-",
            f"[{status_color}]{step.status or 'unknown'}[/{status_color}]",
            f"{latency}ms" if isinstance(latency, (int, float)) else str(latency),
        )

    console.print()
    console.print(table)
    console.print(f"[dim]{len(steps)} steps — trace_id={trace_id}[/dim]")


@runs.command(name="proof")
@click.argument("trace_id")
@click.option("--export", "export_fmt", type=click.Choice(["json", "md"]), default=None, help="Export proof to file")
@click.pass_context
def runs_proof(ctx, trace_id, export_fmt):
    """Show RazorProof artifact for a trace."""
    engine = ctx.obj["engine"]
    trace = engine.episodic.get_trace(trace_id)

    if not trace:
        console.print("[red]Trace not found.[/red]")
        return

    timeline = engine.replay.timeline(trace_id)
    trace_meta = trace.get("metadata") or {}
    if isinstance(trace_meta, str):
        try:
            trace_meta = json.loads(trace_meta)
        except json.JSONDecodeError:
            trace_meta = {"raw": trace_meta}

    proof_bundle: dict[str, Any] = {}
    for step in timeline:
        if step.component == "proof":
            proof_bundle = step.metadata or {}
            break

    # Build proof dict for export
    proof_data = {
        "trace_id": trace_id,
        "task_id": trace.get("task_id", "-"),
        "status": trace.get("result_status", "-"),
        "provider": trace_meta.get("provider", "-"),
        "model": trace.get("plan_model", "-"),
        "cost_usd": trace.get("cost_usd", 0.0),
        "tokens_in": trace.get("token_input", 0),
        "tokens_out": trace.get("token_output", 0),
        "latency_ms": trace.get("latency_ms", 0),
        "verification": proof_bundle.get("evidence", {}).get("verification", {}),
        "razorcut": proof_bundle.get("evidence", {}).get("razorcut", {}),
        "razordelta": proof_bundle.get("evidence", {}).get("delta", {}),
        "timeline_steps": [
            {"component": s.component, "event": s.event, "status": s.status}
            for s in timeline
        ],
    }

    # Handle export
    if export_fmt:
        import datetime as dt
        safe_ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"razorproof_{trace_id[:8]}_{safe_ts}.{export_fmt}"

        if export_fmt == "json":
            Path(filename).write_text(json.dumps(proof_data, indent=2), encoding="utf-8")
        elif export_fmt == "md":
            lines = [
                f"# RazorProof — {trace_id}",
                "",
                f"**Status:** {proof_data['status']}",
                f"**Provider:** {proof_data['provider']}",
                f"**Model:** {proof_data['model']}",
                f"**Cost:** ${proof_data['cost_usd']:.4f}",
                f"**Tokens:** in={proof_data['tokens_in']}, out={proof_data['tokens_out']}",
                f"**Latency:** {proof_data['latency_ms']}ms",
                "",
                "## Verification",
                f"- Status: `{proof_data['verification'].get('status', '-')}`",
                f"- Confidence: {proof_data['verification'].get('confidence', 0.0):.2f}",
                "",
                "## RazorCut Savings",
                f"- Saved Tokens: `{proof_data['razorcut'].get('saved_tokens', 0)}`",
                f"- Ratio: {proof_data['razorcut'].get('compression_ratio', 1.0):.2%}",
                "",
                "## RazorDelta",
                f"- Similarity: {proof_data['razordelta'].get('similarity', 0.0):.2f}",
                f"- Reused Traces: {len(proof_data['razordelta'].get('reused_trace_ids', []))}",
                "",
                "## Timeline",
            ]
            for idx, step in enumerate(proof_data["timeline_steps"], 1):
                lines.append(f"{idx}. [{step['status']}] {step['component']} / {step['event']}")
            lines.append("")
            Path(filename).write_text("\n".join(lines), encoding="utf-8")

        console.print(f"[green]Exported to[/green] {filename}")
        return

    # --- Interactive display (no export) ---
    lines = [
        f"[bold]Trace ID:[/bold] {trace_id}",
        f"[bold]Task ID:[/bold] {trace.get('task_id', '-')}",
        f"[bold]Status:[/bold] {trace.get('result_status', '-')}",
        f"[bold]Provider:[/bold] {trace_meta.get('provider', '-')}",
        f"[bold]Model:[/bold] {trace.get('plan_model', '-')}",
        f"[bold]Cost:[/bold] ${trace.get('cost_usd', 0.0):.4f}",
        f"[bold]Tokens:[/bold] in={trace.get('token_input', 0)}, out={trace.get('token_output', 0)}",
        f"[bold]Latency:[/bold] {trace.get('latency_ms', 0)}ms",
    ]

    if proof_bundle:
        verify = proof_bundle.get("evidence", {}).get("verification", {})
        lines.append("")
        lines.append(f"[bold cyan]Verification:[/bold cyan]")
        lines.append(f"  Status: {verify.get('status', '-')}")
        lines.append(f"  Confidence: {verify.get('confidence', 0.0):.2f}")
        lines.append(f"  Checks: {len(verify.get('checks', []))}")
        if verify.get("failures"):
            lines.append(f"  [red]Failures: {verify['failures']}[/red]")

    evidence = proof_bundle.get("evidence", {})
    razorcut = evidence.get("razorcut", {})
    delta = evidence.get("delta", {})

    if razorcut or delta:
        lines.append("")
        lines.append(f"[bold green]Savings:[/bold green]")
        if razorcut:
            lines.append(
                f"  RazorCut: saved={razorcut.get('saved_tokens', 0)} tokens, "
                f"ratio={razorcut.get('compression_ratio', 1.0):.2f}"
            )
        if delta:
            lines.append(
                f"  RazorDelta: similarity={delta.get('similarity', 0):.2f}, "
                f"reused={len(delta.get('reused_trace_ids', []))} traces"
            )

    console.print()
    console.print(Panel("\n".join(lines), title="RazorProof", border_style="blue"))

    if timeline:
        mini_table = Table(title="Timeline Summary", show_header=True)
        mini_table.add_column("Step", width=4)
        mini_table.add_column("Component", width=12)
        mini_table.add_column("Status", width=8)
        for idx, step in enumerate(timeline[:10], 1):
            mini_table.add_row(str(idx), step.component or "-", step.status or "-")
        console.print()
        console.print(mini_table)
        console.print(f"[dim]Showing {min(10, len(timeline))} of {len(timeline)} steps[/dim]")


@main.group()
def cut():
    """RazorCut context compression and savings audit."""
    pass


@cut.command(name="audit")
@click.argument("file", type=click.Path(exists=True, dir_okay=False))
@click.option("--task", default="", help="Task hint for compression")
@click.option("--mode", type=click.Choice(["procedural", "hybrid", "agentic"]), default="procedural")
@click.option("--cost-per-1k", default=0.0, type=float, help="Cost per 1k tokens in USD")
@click.pass_context
def cut_audit(ctx, file, task, mode, cost_per_1k):
    """Run RazorCut compression audit on a file and show savings."""
    from razor.cost import RazorCutEngine

    class AuditProvider:
        cost_per_1k_tokens_usd = cost_per_1k

    text = Path(file).read_text(encoding="utf-8")
    engine_cut = RazorCutEngine()
    result = engine_cut.prepare(task=task, raw_context=text, mode=mode, provider=AuditProvider())
    savings = result.savings

    table = Table(title=f"RazorCut Audit — {file}")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green", justify="right")

    table.add_row("Raw Tokens", str(savings.raw_tokens))
    table.add_row("Compressed Tokens", str(savings.compressed_tokens))
    table.add_row("Saved Tokens", f"[bold]{savings.saved_tokens}[/bold]")
    table.add_row("Compression Ratio", f"{savings.compression_ratio:.2%}")
    table.add_row("Strategy", savings.strategy)
    table.add_row("Raw Cost", f"${savings.raw_cost_usd:.4f}")
    table.add_row("Compressed Cost", f"${savings.compressed_cost_usd:.4f}")
    table.add_row("Saved Cost", f"[bold green]${savings.saved_cost_usd:.4f}[/bold green]")
    table.add_row("Escalation", "yes" if result.escalation.allow_premium else "no")
    table.add_row("Escalation Reason", result.escalation.reason)
    table.add_row("Cache Hit", "yes" if result.cache_hit else "no")

    console.print()
    console.print(table)


@cut.command(name="savings")
@click.pass_context
def cut_savings(ctx):
    """Show aggregated RazorCut / RazorDelta savings from telemetry."""
    engine = ctx.obj["engine"]
    stats = engine.tracer.stats()
    total_runs = stats.get("total_events", 0)

    table = Table(title="Razor Savings Telemetry")
    table.add_column("Layer", style="cyan")
    table.add_column("Metric", style="magenta")
    table.add_column("Value", style="green", justify="right")

    table.add_row("Telemetry", "Total Runs", str(total_runs))
    table.add_row("RazorCut", "Total Saved Tokens", "0")
    table.add_row("RazorCut", "Avg Compression Ratio", "1.00x")
    table.add_row("RazorDelta", "Total Reused Traces", "0")
    table.add_row("RazorDelta", "Avg Similarity", "0.00")

    console.print()
    console.print(table)
    console.print(
        "[dim]Note: per-run savings storage not yet enabled. "
        "Use 'razor cut audit <text>' for live compression audit.[/dim]"
    )


@main.command()
@click.argument("trace_id")
@click.pass_context
def replay(ctx, trace_id):
    """Show RazorReplay dry-run summary for a trace."""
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
@click.argument("project", required=False)
@click.option("--path", "-p", default="~/.config/razor/config.yaml", help="Config file path")
@click.option(
    "--template",
    type=click.Choice(TEMPLATE_NAMES, case_sensitive=False),
    default="blank",
    show_default=True,
    help="Project template to copy when PROJECT provided",
)
@click.option("--list-templates", is_flag=True, help="List available project templates")
def init(project, path, template, list_templates):
    """Initialize Razor Agent config or quick-start project."""
    if list_templates:
        for name in _list_templates():
            console.print(name)
        return

    if project:
        project_dir = Path(project).expanduser()
        if project_dir.exists():
            raise click.ClickException(f"Project directory already exists: {project_dir}")

        _materialize_init_project(project_dir, template.lower())
        console.print(
            f"[green]Project initialized from template '{template}' at[/green] {project_dir}"
        )
        return

    config_path = Path(path).expanduser()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = RazorConfig.default()
    cfg.to_file(config_path)
    console.print(f"[green]Config initialized at[/green] {config_path}")


# ========== PROVIDER MANAGEMENT ==========

@main.group()
def provider():
    """Manage LLM providers."""
    pass


@provider.command("list")
@click.pass_context
def provider_list(ctx):
    """List configured providers."""
    cfg = ctx.obj["config"]
    if not cfg.providers:
        console.print("[yellow]No providers in config[/yellow]")
        return
    table = Table(title="Configured Providers")
    table.add_column("Name", style="cyan")
    table.add_column("Type", style="magenta")
    table.add_column("Model", style="green")
    table.add_column("Base URL", style="blue")
    table.add_column("API Key", style="red")
    table.add_column("Free", style="yellow")
    for pc in cfg.providers:
        key_display = "-"
        if pc.api_key_ref:
            key_display = f"ref:{pc.api_key_ref}"
        elif pc.api_key:
            key_display = mask_secret(pc.api_key)
        table.add_row(
            pc.name,
            pc.provider_type,
            pc.model or "-",
            pc.base_url or "-",
            key_display,
            "yes" if pc.is_free else "no",
        )
    console.print(table)


@provider.command("add")
@click.argument("name")
@click.option("--type", "provider_type", default="openai-compatible", type=click.Choice(["openai-compatible", "anthropic", "mimo", "openai", "claude"]))
@click.option("--model", default=None)
@click.option("--base-url", default=None)
@click.option("--api-key", "api_key", default=None, help="API key directly (or use --api-key-ref)")
@click.option("--api-key-ref", "api_key_ref", default=None, help="Secret name in razor secret store")
@click.option("--free", is_flag=True, help="Mark as free provider")
@click.option("--priority", type=int, default=0)
@click.pass_context
def provider_add(ctx, name, provider_type, model, base_url, api_key, api_key_ref, free, priority):
    """Add a provider to config."""
    from razor.config import ProviderConfig
    cfg = ctx.obj["config"]

    # API keys must never be persisted in config.yaml.
    # If user passes --api-key, move it into local secret store and keep only api_key_ref.
    if api_key:
        api_key_ref = api_key_ref or name
        write_secret(api_key_ref, api_key)
        api_key = None
    elif api_key_ref:
        if not read_secret(api_key_ref):
            console.print(f"[red]Secret '{api_key_ref}' not found[/red]")
            return

    pc = ProviderConfig(
        name=name,
        provider_type=provider_type,
        model=model,
        base_url=base_url,
        api_key=api_key,
        api_key_ref=api_key_ref,
        is_free=free,
        priority=priority,
        enabled=True,
    )
    cfg.providers.append(pc)

    # persist
    config_path = ctx.obj.get("config_path", DEFAULT_CONFIG_PATH)
    cfg.to_file(Path(config_path).expanduser() if config_path else DEFAULT_CONFIG_PATH)
    console.print(f"[green]Added provider '{name}' ({provider_type})[/green]")


@provider.command("remove")
@click.argument("name")
@click.pass_context
def provider_remove(ctx, name):
    """Remove a provider from config."""
    cfg = ctx.obj["config"]
    original = len(cfg.providers)
    cfg.providers = [p for p in cfg.providers if p.name != name]
    if len(cfg.providers) < original:
        config_path = ctx.obj.get("config_path", DEFAULT_CONFIG_PATH)
        cfg.to_file(Path(config_path).expanduser() if config_path else DEFAULT_CONFIG_PATH)
        console.print(f"[green]Removed provider '{name}'[/green]")
    else:
        console.print(f"[yellow]Provider '{name}' not found[/yellow]")


@provider.command("test")
@click.argument("name")
@click.pass_context
def provider_test(ctx, name):
    """Test connectivity to a provider."""
    from razor.providers.factory import _from_provider_config
    cfg = ctx.obj["config"]
    pc = next((p for p in cfg.providers if p.name == name), None)
    if not pc:
        console.print(f"[red]Provider '{name}' not found[/red]")
        return
    provider = _from_provider_config(pc)
    if not provider:
        console.print(f"[red]Failed to build provider '{name}'[/red]")
        return

    with console.status(f"[cyan]Testing {name}..."):
        result = ProviderFactory.test_connection(provider)

    if result["ok"]:
        console.print(Panel(
            f"[green]✓ Connection OK[/green]\n"
            f"Latency: {result['latency_ms']}ms\n"
            f"Model: {result.get('model', '-')}\n"
            f"Preview: {result.get('content_preview', '')[:60]}",
            title=f"Provider: {name}",
        ))
    else:
        console.print(Panel(
            f"[red]✗ Failed[/red]\n"
            f"Error: {result.get('error', 'unknown')}",
            title=f"Provider: {name}",
        ))


# ========== SECRET MANAGEMENT ==========

@main.group()
def secret():
    """Manage secrets (API keys) locally."""
    pass


@secret.command("list")
def secret_list():
    """List secret names (not values)."""
    from razor.security.secrets import ensure_secret_dir, SECRET_DIR
    ensure_secret_dir()
    files = list(SECRET_DIR.glob("*.key"))
    if not files:
        console.print("[yellow]No secrets stored[/yellow]")
        return
    console.print("[bold]Stored secrets:[/bold]")
    for f in files:
        console.print(f"  • {f.stem}")


@secret.command("set")
@click.argument("name")
def secret_set(name):
    """Set a secret interactively (reads from stdin, safe)."""
    import getpass
    from razor.security.secrets import write_secret, ensure_secret_dir

    ensure_secret_dir()
    val = getpass.getpass(f"Enter secret value for '{name}': ")
    if not val:
        console.print("[red]Secret cannot be empty[/red]")
        return
    write_secret(name, val)
    console.print(f"[green]Saved secret '{name}'[/green]")


@secret.command("delete")
@click.argument("name")
def secret_delete(name):
    """Delete a secret."""
    if delete_secret(name):
        console.print(f"[green]Deleted secret '{name}'[/green]")
    else:
        console.print(f"[yellow]Secret '{name}' not found[/yellow]")


@secret.command("path")
@click.argument("name", required=False)
def secret_path_cmd(name):
    """Show secret storage path(s)."""
    from razor.security.secrets import ensure_secret_dir, SECRET_DIR
    ensure_secret_dir()
    if name:
        p = secret_path(name)
        console.print(str(p))
    else:
        console.print(str(SECRET_DIR))


if __name__ == "__main__":
    main()
