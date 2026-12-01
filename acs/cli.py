"""``acs`` command line.

    acs run --goal "..." [--repo .] [--allow-destructive] [--allow-external] [--sandbox swerex|e2b|local]
    acs resume <run_id> [--repo .]
    acs inspect-run <run_id> [--repo .]
    acs sandbox build-image
    acs mcp serve --run <run_id> [--repo .]      # expose the 7 command tools over stdio
    acs clean <run_id> [--repo .]                 # remove leftover worktrees / hypothesis branches of a run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from acs import PROTOCOL_VERSION, __version__
from acs.config import AcsConfig, OptInPolicy


def _config(args: argparse.Namespace) -> AcsConfig:
    overrides = {}
    if getattr(args, "sandbox", None):
        overrides["sandbox"] = args.sandbox
    return AcsConfig(**overrides)


def _print_outcome(out) -> None:
    print(f"\nACS run {out.run_id}: {out.status}")
    print(f"  result branch : {out.result_branch}")
    print(f"  run directory : {out.run_dir}")
    if out.diff_stat:
        print("  diff stat     :\n    " + out.diff_stat.replace("\n", "\n    "))
    for b in out.bundles:
        print(f"  ESCALATED {b.dag_node_id}: [{b.breaker}] {b.reason}")
        print(f"    bundle: {out.run_dir / 'bundle' / (b.dag_node_id + '.md')}")


def cmd_run(args: argparse.Namespace) -> int:
    from acs import engine

    repo = Path(args.repo).resolve()
    policy = OptInPolicy.load(repo)
    if args.allow_destructive or args.allow_external:
        policy = policy.model_copy(
            update={"allow_destructive": policy.allow_destructive or args.allow_destructive,
                    "allow_external": policy.allow_external or args.allow_external}
        )  # fmt: skip
    try:
        out = asyncio.run(engine.run(args.goal, repo, config=_config(args), policy=policy))
    except engine.PreflightError as exc:
        print(f"preflight failed: {exc}", file=sys.stderr)
        return 2
    _print_outcome(out)
    return 0 if out.status == "DONE" else 3


def cmd_resume(args: argparse.Namespace) -> int:
    from acs import engine

    try:
        out = asyncio.run(engine.resume(args.run_id, Path(args.repo), config=_config(args)))
    except engine.PreflightError as exc:
        print(f"cannot resume: {exc}", file=sys.stderr)
        return 2
    _print_outcome(out)
    return 0 if out.status == "DONE" else 3


def cmd_inspect_run(args: argparse.Namespace) -> int:
    from acs.runtime.worktree import run_git
    from acs.store import RunStore

    repo = Path(run_git(Path(args.repo), ["rev-parse", "--show-toplevel"]).strip())
    store = RunStore(repo, args.run_id)
    info = store.load_run()
    print(json.dumps(info.model_dump(), indent=2))
    if store.has_dag():
        for node in store.load_dag().nodes:
            tree = store.load_tree(node.id)
            print(f"\n{node.id} [{store.node_status(node.id) or 'pending'}] {node.goal}")
            for h in tree.nodes.values():
                print(f"   {h.branch_id:<14} parent={h.parent_branch:<12} d={h.depth} {h.status:<7} "
                      f"prior={h.prior_value:.2f} best={h.best_reward:.2f}  {h.title}")  # fmt: skip
            for f in store.failures(node.id):
                print(f"   ! {f.render()}")
    return 0


def cmd_build_image(args: argparse.Namespace) -> int:
    from acs.runtime.sandbox.swerex import build_image

    cfg = AcsConfig()
    build_image(cfg.sandbox_image, cfg.sandbox_base_image, cfg.sandbox_packages)
    print(f"built {cfg.sandbox_image}")
    return 0


def cmd_mcp_serve(args: argparse.Namespace) -> int:
    from acs.commands.services import Services
    from acs.mcp_server import build_mcp_server
    from acs.observability.tracer import make_tracer
    from acs.reasoning.reasoner import Reasoner
    from acs.runtime.sandbox import make_sandbox
    from acs.runtime.worktree import WorktreeManager
    from acs.store import RunStore

    cfg = AcsConfig()
    wm = WorktreeManager(Path(args.repo), args.run)
    store = RunStore(wm.repo, args.run)
    info = store.load_run()
    from acs.engine import _make_rubric

    svc = Services(repo=wm.repo, run_id=args.run, goal=info.goal, config=cfg, policy=OptInPolicy.load(wm.repo),
                   store=store, worktrees=wm, sandbox=make_sandbox(cfg), rubric=_make_rubric(cfg, Reasoner(cfg)),
                   tracer=make_tracer(store.dir))  # fmt: skip
    build_mcp_server(svc).run(transport="stdio")
    return 0


def cmd_clean(args: argparse.Namespace) -> int:
    from acs.runtime.worktree import WorktreeManager, run_git

    wm = WorktreeManager(Path(args.repo), args.run_id)
    for path in wm.worktrees():
        if f"/.acs/worktrees/{args.run_id}/" in path.replace("\\", "/") + "/":
            run_git(wm.repo, ["worktree", "remove", "--force", "--force", path], check=False)
    for br in wm.acs_branches():
        if br != wm.result_branch or args.all:
            run_git(wm.repo, ["branch", "-D", br], check=False)
    run_git(wm.repo, ["worktree", "prune"], check=False)
    print("cleaned", args.run_id)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="acs", description=f"ACS {__version__} - Artifact Command System (protocol v{PROTOCOL_VERSION})")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="run the autonomous five-stage CoT loop on a goal")
    r.add_argument("--goal", required=True)
    r.add_argument("--repo", default=".")
    r.add_argument("--sandbox", choices=["swerex", "e2b", "local"])
    r.add_argument("--allow-destructive", action="store_true", help="pre-run opt-in for destructive commands (R-6.3)")
    r.add_argument("--allow-external", action="store_true", help="pre-run opt-in for external side effects (R-6.3)")
    r.set_defaults(fn=cmd_run)

    s = sub.add_parser("resume", help="resume an interrupted run from its last LangGraph checkpoint")
    s.add_argument("run_id")
    s.add_argument("--repo", default=".")
    s.add_argument("--sandbox", choices=["swerex", "e2b", "local"])
    s.set_defaults(fn=cmd_resume)

    i = sub.add_parser("inspect-run", help="print a run's DAG, hypothesis trees and episodic failures")
    i.add_argument("run_id")
    i.add_argument("--repo", default=".")
    i.set_defaults(fn=cmd_inspect_run)

    sb = sub.add_parser("sandbox", help="sandbox utilities")
    sbs = sb.add_subparsers(dest="sandbox_cmd", required=True)
    bi = sbs.add_parser("build-image", help="build the offline SWE-ReX sandbox image")
    bi.set_defaults(fn=cmd_build_image)

    m = sub.add_parser("mcp", help="MCP server")
    ms = m.add_subparsers(dest="mcp_cmd", required=True)
    serve = ms.add_parser("serve", help="serve the 7 command tools over stdio for an existing run")
    serve.add_argument("--run", required=True)
    serve.add_argument("--repo", default=".")
    serve.set_defaults(fn=cmd_mcp_serve)

    c = sub.add_parser("clean", help="remove leftover worktrees and hypothesis branches of a run")
    c.add_argument("run_id")
    c.add_argument("--repo", default=".")
    c.add_argument("--all", action="store_true", help="also delete the result branch")
    c.set_defaults(fn=cmd_clean)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
