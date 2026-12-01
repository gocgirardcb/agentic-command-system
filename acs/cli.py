"""``acs`` command line.

    acs run --goal "..." [--repo .] [--allow-destructive] [--allow-external] [--sandbox swerex|e2b|local]
    acs resume <run_id> [--repo .]
    acs inspect-run <run_id> [--repo .]
    acs install [project] [--skip-image] [--force] # wire ACS into a project for Claude Code
    acs uninstall [project]
    acs doctor [project]
    acs sandbox build-image
    acs mcp serve --project <dir>                 # control server: start / status / resume runs (Claude Code)
    acs mcp serve --run <run_id> [--repo .]       # run-scoped server: the 7 command tools over stdio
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
    return AcsConfig.for_repo(Path(getattr(args, "repo", ".")), sandbox=getattr(args, "sandbox", None))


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
        out = asyncio.run(engine.run(args.goal, repo, config=_config(args), policy=policy, run_id=args.run_id))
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
    if args.project:
        from acs.control import Controller, build_control_server

        build_control_server(Controller(Path(args.project))).run(transport="stdio")
        return 0
    if not args.run:
        print("acs mcp serve needs --project <dir> or --run <run_id>", file=sys.stderr)
        return 2
    from acs.commands.services import Services
    from acs.mcp_server import build_mcp_server
    from acs.observability.tracer import make_tracer
    from acs.reasoning.reasoner import Reasoner
    from acs.runtime.sandbox import make_sandbox
    from acs.runtime.worktree import WorktreeManager
    from acs.store import RunStore

    cfg = AcsConfig.for_repo(Path(args.repo))
    wm = WorktreeManager(Path(args.repo), args.run)
    store = RunStore(wm.repo, args.run)
    info = store.load_run()
    from acs.engine import _make_rubric

    svc = Services(repo=wm.repo, run_id=args.run, goal=info.goal, config=cfg, policy=OptInPolicy.load(wm.repo),
                   store=store, worktrees=wm, sandbox=make_sandbox(cfg), rubric=_make_rubric(cfg, Reasoner(cfg)),
                   tracer=make_tracer(store.dir, cfg.langfuse_enabled, cfg.require_langfuse))  # fmt: skip
    build_mcp_server(svc).run(transport="stdio")
    return 0


def _print_report(title: str, rep) -> None:
    print(f"{title}: {rep.project}")
    for label, items in (("wrote", rep.written), ("merged", rep.merged), ("skipped", rep.skipped), ("note", rep.notes)):
        for item in items:
            print(f"  {label:<7} {item}")


def cmd_install(args: argparse.Namespace) -> int:
    from acs.doctor import ready, render, run_checks
    from acs.installer import install

    rep = install(Path(args.project), build_image=not args.skip_image, force=args.force)
    _print_report("ACS installed", rep)
    checks = run_checks(rep.project)
    print("\n" + render(checks))
    print("\nNext: open the project in Claude Code and run /acs-doctor, then /acs-run <goal>.")
    return 0 if ready(checks) else 1


def cmd_uninstall(args: argparse.Namespace) -> int:
    from acs.installer import uninstall

    _print_report("ACS uninstalled", uninstall(Path(args.project)))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from acs.doctor import ready, render, run_checks

    checks = run_checks(Path(args.project))
    print(render(checks))
    return 0 if ready(checks) else 1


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
    r.add_argument("--run-id", help=argparse.SUPPRESS)
    r.set_defaults(fn=cmd_run)

    ins = sub.add_parser("install", help="wire ACS into a project for Claude Code (MCP server, /acs-* commands)")
    ins.add_argument("project", nargs="?", default=".")
    ins.add_argument("--skip-image", action="store_true", help="do not build the SWE-ReX sandbox image")
    ins.add_argument("--force", action="store_true", help="overwrite modified ACS-managed files")
    ins.set_defaults(fn=cmd_install)

    un = sub.add_parser("uninstall", help="remove what `acs install` added (keeps policy, config and runs)")
    un.add_argument("project", nargs="?", default=".")
    un.set_defaults(fn=cmd_uninstall)

    doc = sub.add_parser("doctor", help="check whether this machine and project are ready to run ACS")
    doc.add_argument("project", nargs="?", default=".")
    doc.set_defaults(fn=cmd_doctor)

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
    serve = ms.add_parser("serve", help="serve ACS over stdio: --project (control tools) or --run (7 command tools)")
    serve.add_argument("--project", help="project directory: start/status/resume tools for Claude Code")
    serve.add_argument("--run", help="existing run id: the seven run-scoped command tools")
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
