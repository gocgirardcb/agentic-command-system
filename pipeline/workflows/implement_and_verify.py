"""Deterministic Google Antigravity `run_workflow` runner for UCCS IMPLEMENT, TEST & VALIDATE.

Self-contained (stdlib only — `run_workflow` scripts do not import local workspace modules).
Wraps deterministic `uccs.py lane-check` pre/post snapshots around parallel `workspace="branch"`
(or configurable `workspace_mode="share"`) N-way slice waves (max 4 concurrent slices per wave on
disjoint `owned_prefixes`), enforces typed JSON-Schema handoffs via `finish`, and keeps
`security-auditor` pinned to `model="pro"` before returning to `uccs-orchestrator` for human
merge / VALIDATE HARD GATES.

Expected `args` dict:
    mode_phase: "implement" | "qa_validate" (default: "implement")
    workspace_mode: "branch" | "share" (default: "branch")
    repo: str (optional; defaults to WORKSPACES[0])
    uccs_cli: str (optional; defaults to "docs/uccs/tools/uccs.py" if present, else "tools/uccs.py")
    base_sha: str (required when verifying worktree branch merges)
    exclude_regen: list[str] (optional, e.g. ["node_modules", "target"])
    lanes: list[dict] for single-wave "implement" (max 4 slices):
        [
          {
            "agent": "backend-engineer",
            "role": "Backend Slice 1 — Auth rotation",
            "model": "inherit",   # "inherit" | "flash" | "pro"
            "owned_prefixes": ["src/auth"],
            "prompt": "...",
            "worktree_spec": ""   # optional "name=/abs/path" when explicit git worktree is used
          }
        ]
    qa_prompt: str (for "qa_validate")
    security_prompt: str (for "qa_validate")
    run_security_review: bool (default: True in "qa_validate")
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

LANE_HANDOFF_SCHEMA = {
    "type": "object",
    "required": [
        "from_agent",
        "done",
        "worktree_branch",
        "commit_sha",
        "lane_files_changed",
        "artifacts",
        "evidence",
        "deviations",
        "open_issues",
        "decisions_needed",
        "next_step",
    ],
    "properties": {
        "from_agent": {"type": "string"},
        "done": {"type": "string"},
        "worktree_branch": {"type": "string"},
        "commit_sha": {"type": "string"},
        "lane_files_changed": {"type": "array", "items": {"type": "string"}},
        "artifacts": {"type": "string"},
        "evidence": {"type": "string"},
        "sec_base": {"type": "string"},
        "deviations": {"type": "string"},
        "open_issues": {"type": "string"},
        "decisions_needed": {"type": "array", "items": {"type": "string"}},
        "verdict": {"type": "string"},
        "next_step": {"type": "string"},
    },
}

repo_root = Path(args.get("repo") or (WORKSPACES[0] if WORKSPACES else ".")).resolve()
default_cli = repo_root / "docs" / "uccs" / "tools" / "uccs.py"
if not default_cli.is_file():
    default_cli = repo_root / "tools" / "uccs.py"
uccs_cli = Path(args.get("uccs_cli") or str(default_cli)).resolve()
exclude_regen = args.get("exclude_regen") or []
workspace_mode = args.get("workspace_mode") or "branch"
if workspace_mode not in ("branch", "share"):
    raise ValueError(f"Unsupported workspace_mode: {workspace_mode!r}; expected 'branch' or 'share'")


def run_lane_check(sub_args):
    cmd = [sys.executable, str(uccs_cli), "lane-check", *sub_args]
    proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"UCCS lane-check failed (rc={proc.returncode}): {' '.join(sub_args)}\n"
            f"STDERR: {proc.stderr.strip()}\nSTDOUT: {proc.stdout.strip()}"
        )
    return proc.stdout.strip()


def _validate_disjoint_wave_lanes(lane_list):
    if len(lane_list) > 4:
        raise ValueError(f"Parallel wave exceeds max 4 concurrent engineering slices ({len(lane_list)})")
    seen_prefixes = []
    for idx, ln in enumerate(lane_list):
        prefixes = [p.strip("/").replace("\\", "/") for p in (ln.get("owned_prefixes") or []) if p.strip("/")]
        if not prefixes:
            raise ValueError(f"Slice #{idx + 1} ({ln.get('role') or ln.get('agent')}) must declare non-empty owned_prefixes")
        for pref in prefixes:
            for prev_idx, prev_pref in seen_prefixes:
                if pref == prev_pref or pref.startswith(prev_pref + "/") or prev_pref.startswith(pref + "/"):
                    raise ValueError(
                        f"Overlapping owned_prefixes in wave: slice #{prev_idx + 1} ({prev_pref!r}) vs #{idx + 1} ({pref!r})"
                    )
            seen_prefixes.append((idx, pref))


mode_phase = args.get("mode_phase", "implement")
summary = {"mode_phase": mode_phase, "workspace_mode": workspace_mode, "lane_checks": [], "handoffs": [], "decisions_needed": []}

with tempfile.TemporaryDirectory(prefix="uccs-wf-") as tmp_dir:
    snap_path = os.path.join(tmp_dir, "uccs-before.json")

    if mode_phase == "implement":
        lanes = args.get("lanes") or []
        if not lanes:
            raise ValueError("implement_and_verify.py requires non-empty `args['lanes']` when mode_phase='implement'")
        _validate_disjoint_wave_lanes(lanes)

        phase("1. Pre-Dispatch Deterministic Snapshot")
        snap_cmd = ["snapshot", "--repo", str(repo_root), "--out", snap_path]
        for reg in exclude_regen:
            snap_cmd.extend(["--exclude-regen", reg])
        snap_msg = run_lane_check(snap_cmd)
        summary["lane_checks"].append(snap_msg)
        log(snap_msg)

        phase(f"2. Parallel Isolated Slice Wave ({len(lanes)} slices, workspace={workspace_mode})")

        def _spawn_lane(lane_cfg):
            a_name = lane_cfg["agent"]
            role_label = lane_cfg.get("role") or f"Lane: {a_name}"
            mdl = lane_cfg.get("model") or "inherit"
            owned = ", ".join(lane_cfg.get("owned_prefixes") or [])
            full_prompt = (
                f"Owned paths (strictly edit only these): {owned}\n"
                f"{lane_cfg['prompt']}\n\n"
                "Commit your slice changes cleanly inside your isolated workspace before calling `finish`."
            )
            return agent(
                full_prompt,
                schema=LANE_HANDOFF_SCHEMA,
                role=role_label,
                type_name=a_name,
                workspace=workspace_mode,
                model=mdl,
            )

        lane_results = await parallel(lanes, _spawn_lane)
        for lr in lane_results:
            summary["handoffs"].append(lr)
            summary["decisions_needed"].extend(lr.get("decisions_needed") or [])
            log(f"Slice {lr['from_agent']} finished: {lr['done']}")

        phase("3. Post-Dispatch Main Workspace Tamper Verification")
        wt_specs = [ln["worktree_spec"] for ln in lanes if ln.get("worktree_spec")]
        if wt_specs:
            ver_cmd = ["verify", "--repo", str(repo_root), "--before", snap_path, "--lane", "worktree"]
            for wts in wt_specs:
                ver_cmd.extend(["--worktree", wts])
            ver_msg = run_lane_check(ver_cmd)
        else:
            # Antigravity `workspace="branch"`/`"share"` workspaces execute outside the primary working tree,
            # so zero files, refs, or protected configs in `repo_root` may change during parallel execution.
            ver_msg = run_lane_check(
                ["verify", "--repo", str(repo_root), "--before", snap_path, "--lane", "custom"]
            )
        summary["lane_checks"].append(ver_msg)
        log(ver_msg)

        base_sha = args.get("base_sha", "")
        if base_sha and wt_specs:
            for ln, lr in zip(lanes, lane_results):
                if ln.get("worktree_spec") and lr.get("worktree_branch") and lr["worktree_branch"] != "n/a":
                    mrg_cmd = [
                        "verify-merge",
                        "--repo",
                        str(repo_root),
                        "--worktree",
                        ln["worktree_spec"],
                        "--base",
                        base_sha,
                        "--branch",
                        lr["worktree_branch"],
                    ]
                    if lr.get("commit_sha") and lr["commit_sha"] != "n/a":
                        mrg_cmd.extend(["--expected-sha", lr["commit_sha"]])
                    for pref in ln.get("owned_prefixes") or []:
                        mrg_cmd.extend(["--allow-prefix", pref])
                    mrg_msg = run_lane_check(mrg_cmd)
                    summary["lane_checks"].append(mrg_msg)
                    log(mrg_msg)

    elif mode_phase == "qa_validate":
        phase("1. Pre-QA Snapshot")
        snap_cmd = ["snapshot", "--repo", str(repo_root), "--out", snap_path]
        for reg in exclude_regen:
            snap_cmd.extend(["--exclude-regen", reg])
        snap_msg = run_lane_check(snap_cmd)
        summary["lane_checks"].append(snap_msg)
        log(snap_msg)

        phase("2. Independent QA Verification")
        qa_out = await agent(
            args.get("qa_prompt") or "Run independent QA suite and write docs/TEST-PLAN.md and docs/TEST-REPORT.md.",
            schema=LANE_HANDOFF_SCHEMA,
            role="QA Engineer",
            type_name="qa-engineer",
            workspace="inherit",
            model=args.get("qa_model", "inherit"),
        )
        summary["handoffs"].append(qa_out)
        summary["decisions_needed"].extend(qa_out.get("decisions_needed") or [])
        log(f"QA completed: {qa_out['done']}")

        phase("3. Post-QA Deterministic Lane Check")
        qa_ver = run_lane_check(["verify", "--repo", str(repo_root), "--before", snap_path, "--lane", "qa"])
        summary["lane_checks"].append(qa_ver)
        log(qa_ver)

        if bool(args.get("run_security_review", True)):
            phase("4. Independent Security Source Review (Review 2, Pro)")
            sec_out = await agent(
                (args.get("security_prompt") or "Run Review 2 (Source + QA report) against UCCS Core §1.1.")
                + f"\n\nQA Handoff Summary:\n{json.dumps(qa_out, indent=2)}",
                schema=LANE_HANDOFF_SCHEMA,
                role="Security Auditor (Review 2: Source)",
                type_name="security-auditor",
                workspace="inherit",
                model="pro",
            )
            summary["handoffs"].append(sec_out)
            summary["decisions_needed"].extend(sec_out.get("decisions_needed") or [])
            summary["security_verdict"] = sec_out.get("verdict", "N/A")
            log(f"Security Review 2 completed: verdict={summary['security_verdict']}")
    else:
        raise ValueError(f"Unsupported mode_phase: {mode_phase!r}")

print(json.dumps(summary, indent=2))
