#!/usr/bin/env python3
"""Q9 approval + publication guard for ns-qa-homologation. Stdlib only. Posts nothing.

Builds RUN_DIR/preview.md (the one file the human approves), records the
answer in run.json, hands the agent the publish payload parsed back from the
approved preview, and records the outcome (references/publication.md).

Usage (every subcommand: --run-dir RUN_DIR --profile PROFILE_MD [--repo .]):
  qa_publish_plan.py preview [--current-status LABEL] [--dev-current-status LABEL] [--not-uploaded PATH]...
                                              write preview.md, open the preview_approval pause
                                              (--current-status: QA issue status read before; required when the
                                              preview names a status; --dev-current-status: same for the dev issue
                                              when tracker.dev_result names one; --not-uploaded: files whose upload
                                              failed)
  qa_publish_plan.py approval --answer A [--answer-text TEXT]
                                              A = approve | adjust | do_not_publish; TEXT = the human's reply
                                              verbatim (required for runs created by 0.12.0+)
  qa_publish_plan.py payload [--offline]      print the payload (--offline: also publish-payload.md)
  qa_publish_plan.py status-check --current-status LABEL [--side qa|dev] [--seen-run RUN_ID]...
                                              right before set_issue_status: set only over the side's *_running and
                                              with no newer run marker on the issue; records run.json
                                              publication.status_guard (qa) / dev_status_guard (dev)
  qa_publish_plan.py record --state S [--published-part N]... [--not-uploaded PATH]... [--note-id ID]...
                                              S = published | partial (add_issue_comment failed after part N) |
                                              offline; writes publish.json + run.json outcome

Exit codes (1 never returned by design):
  0  done
  2  refused: effective level below L2, a gate not passed, profile changed since Q0, verdict/judgment
     stale, report.md contradicting them, judge loop not passed without the human answer publish_anyway /
     publish_with_status, verdict Blocked (loop blocked), preview not approved / changed after approval /
     stale / changing an already published part, publication already recorded, status guard missing,
     attachment file not matching the ledger (ledger gate)
  3  invalid input: unreadable/unparseable file, invalid profile, bad usage
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "publish_plan", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_artifacts import (  # noqa: E402
    JUDGMENT_FILE,
    LEDGER_FILE,
    PREVIEW_FILE,
    RUN_FILE,
    TEMPLATES,
    VERDICT_FILE,
    checked_ledger,
    evidence_folder,
    read_json,
    read_text,
    require_profile_pin,
)
from qa_automation_rules import (  # noqa: E402
    AUTOMATION_LEVEL,
    automation_cell,
    automation_terminal,
    selection_problems,
)
from qa_common import (  # noqa: E402
    InvalidInput,
    created_since,
    Rejected,
    sha256_file,
    utc_timestamp,
    write_json_atomic,
    write_text_atomic,
)
from qa_i18n import GuardWords, Labels  # noqa: E402
from qa_judge_rules import LOOP_BLOCKED, LOOP_COMPLEMENT, LOOP_PASSED, AdherenceMissing, judge  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_policy import QaPolicy, load_policy  # noqa: E402
from qa_profile_rules import status_labels  # noqa: E402
from qa_publish_rules import (  # noqa: E402
    MARKER_PREFIX,
    DevStatus,
    PreviewFormatError,
    PublicationPlan,
    balance_problems,
    batch_attachments,
    body_sha256,
    captures_of,
    comment_bodies,
    dev_status_change,
    intro_lines,
    parse_preview,
    published_part_problems,
    render_preview,
    report_conflicts,
    secret_problems,
    status_change,
    status_guard,
    target_of,
)
from qa_report import load_report_inputs  # noqa: E402
from qa_report_rules import check as check_report  # noqa: E402
from qa_run_rules import (  # noqa: E402
    ANSWER_TEXT_SINCE,
    PUBLISH_ANYWAY,
    PREVIEW_REASON,
    PUBLISH_WITH_STATUS,
    RELEASE_ANSWERS,
    check_run,
)
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402
from qa_summary import Summary  # noqa: E402
from qa_verdict_rules import VERDICTS, evaluate  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
REPORT_FILE = "report.md"
PAYLOAD_MD_FILE = "publish-payload.md"
PUBLISH_FILE = "publish.json"
PUBLISHING_LEVELS = ("L2", "L3")
REQUIRED_PHASES = ("Q7", "Q7b")
ANSWERS = ("approve", "adjust", "do_not_publish")
BELOW_MIN_REASON = "below_min_score"
RENDERED_REPORT_SINCE = "0.7.0"  # runs created by this version or later publish the rendered report.md only
STATUS_GUARD_SINCE = "0.8.0"  # runs created by this version or later record status-check before set_issue_status


def _checked_run(run_dir: Path) -> dict:
    run = read_json(run_dir / RUN_FILE, RUN_FILE)
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"{RUN_FILE} {error}" for error in report.errors))
    level = run["level"]["effective"]
    if level not in PUBLISHING_LEVELS:
        raise Rejected(f"effective {level}: no publication (report stays local)")
    states = {item["phase"]: item["state"] for item in run["phases"]}
    missing = [phase for phase in REQUIRED_PHASES if states.get(phase) != "passed"]
    if missing:
        raise Rejected(f"{', '.join(missing)} not passed in {RUN_FILE}: publish only after the verdict and the judge")
    if level == AUTOMATION_LEVEL and not automation_terminal(run):
        raise Rejected(f"Q8 not passed or skipped in {RUN_FILE}: at L3 automation runs before publication")
    return run


def _same_as_file(run_dir: Path, name: str, expected: dict, rerun: str) -> None:
    if read_json(run_dir / name, name) != expected:
        raise Rejected(f"{name} stale or edited: re-run {rerun}")


def _latest_answer(run: dict, reason: str) -> str | None:
    answers = [pause["answer"] for pause in run["pauses"] if pause["reason"] == reason]
    return answers[-1] if answers else None


def _judge_allows(run: dict, judgment: dict) -> None:
    """Loop passed, or ended (below min_score / an AC without proof) with the recorded human answer publish_anyway
    or publish_with_status. Verdict Blocked (loop blocked) publishes nothing."""
    state = judgment["loop"]["state"]
    if state == LOOP_COMPLEMENT:
        raise Rejected("judge loop not finished (complement): run the complement round first")
    if state == LOOP_BLOCKED:
        raise Rejected("verdict Blocked with nothing a round can fix (judge loop blocked): nothing is published; "
                       "end the run with Q10 outcome blocked")
    if state == LOOP_PASSED:
        return
    if _latest_answer(run, BELOW_MIN_REASON) not in RELEASE_ANSWERS:
        raise Rejected(f"judge loop {state} ({judgment['loop']['reason']}): publication needs the human answer "
                       f"{PUBLISH_ANYWAY} or {PUBLISH_WITH_STATUS} on a {BELOW_MIN_REASON} pause")


def _held_status(run: dict, judgment: dict) -> str | None:
    """Why the result status is withheld: below the bar (loop not passed) the comment may go out, the status only
    with the explicit answer publish_with_status."""
    if judgment["loop"]["state"] == LOOP_PASSED or _latest_answer(run, BELOW_MIN_REASON) == PUBLISH_WITH_STATUS:
        return None
    return (f"judge loop {judgment['loop']['state']}: comment only; the status needs the human answer "
            f"{PUBLISH_WITH_STATUS} on the {BELOW_MIN_REASON} pause")


def _evidence_folder(run: dict) -> str:
    folder = evidence_folder(run)
    if folder is None:
        raise Rejected(f"{RUN_FILE} registers no evidence_dir: local evidence folder unknown")
    return folder


def _report_text(run_dir: Path, run: dict, profile: Path, repo: Path, language: str) -> str:
    """report.md to publish: for runs created by 0.7.0+ it must equal its rendering (qa_report.py check); the
    result-claim guard runs on every run (safety net)."""
    text = read_text(run_dir / REPORT_FILE)
    if not text.strip():
        raise Rejected(f"{REPORT_FILE} is empty")
    if MARKER_PREFIX in text:
        raise Rejected(f"{REPORT_FILE} contains the idempotency marker prefix {MARKER_PREFIX}")
    if created_since(run, RENDERED_REPORT_SINCE):
        inputs, labels = load_report_inputs(run_dir, profile, repo)
        problems = check_report(inputs, labels, text)
        if problems:
            raise Rejected(*(f"{REPORT_FILE}: {problem}" for problem in problems))
    conflicts = report_conflicts(text, GuardWords.for_tag(language, VERDICTS))
    if conflicts:
        raise Rejected(*conflicts)
    return text


def _secret_values(policy: QaPolicy) -> tuple[str, ...]:
    """Values of the profile's credential env vars set in this environment (never printed)."""
    return tuple(os.environ[name] for name in policy.credentials_env if os.environ.get(name))


@dataclass(frozen=True)
class PreviewInputs:
    """Facts a preview is built from that only the agent can read: files whose upload failed, current status."""

    not_uploaded: tuple[str, ...] = ()
    current_status: str | None = None
    dev_current_status: str | None = None


def saved_inputs(run_dir: Path) -> PreviewInputs:
    """Inputs the saved preview.md declares (none when there is no preview yet)."""
    path = run_dir / PREVIEW_FILE
    if not path.is_file():
        return PreviewInputs()
    try:
        parsed = parse_preview(read_text(path))
    except PreviewFormatError as exc:
        raise Rejected(f"{PREVIEW_FILE} stale or edited ({exc}): regenerate (preview) and ask the human again") from exc
    return PreviewInputs(tuple(parsed["not_uploaded"]), parsed["current_status"], parsed["dev_current_status"])


def _labels(repo: Path, policy: QaPolicy) -> dict:
    path = repo / policy.status_source
    return status_labels(read_text(path)) if path.is_file() else {}


@dataclass
class _Context:
    run_dir: Path
    run: dict
    plan: PublicationPlan
    preview: str  # preview.md text regenerated from the current artifacts
    policy: QaPolicy

    @property
    def preview_path(self) -> Path:
        return self.run_dir / PREVIEW_FILE

    def saved_preview(self) -> str:
        if not self.preview_path.is_file():
            raise Rejected(f"{PREVIEW_FILE} missing: run preview first")
        return read_text(self.preview_path)

    def require_fresh_preview(self) -> str:
        saved = self.saved_preview()
        if saved != self.preview:
            raise Rejected(f"{PREVIEW_FILE} stale or edited: regenerate (preview) and ask the human again")
        return saved

    def publication(self) -> dict:
        return self.run.get("publication") or {"approvals": [], "outcome": None}

    def require_unpublished(self) -> None:
        """Published = final (idempotent re-run of Q9 does nothing); offline may be retried once MCP is back."""
        if "superseded" in self.run:
            raise Rejected("run superseded (the delivery changed after Q1): it never publishes; homologate the new "
                           "delivery in a new run")
        publication = self.publication()
        if publication["outcome"] is not None and publication["outcome"]["state"] == "published":
            raise Rejected("publication already recorded (published): nothing to do")
        if publication["approvals"] and publication["approvals"][-1]["answer"] == "do_not_publish":
            raise Rejected("human answered do_not_publish: run ended unpublished (incomplete)")

    def require_approved(self) -> str:
        """Approved preview, unchanged since approval and still equal to the current artifacts."""
        self.require_unpublished()
        approvals = self.publication()["approvals"]
        last = approvals[-1]["answer"] if approvals else None
        if last != "approve":
            raise Rejected(f"{PREVIEW_FILE} not approved (last answer: {last})")
        if sha256_file(self.preview_path) != approvals[-1]["preview_sha256"]:
            raise Rejected(f"{PREVIEW_FILE} changed after approval (sha256 mismatch): regenerate and ask again")
        return self.require_fresh_preview()

    def save_run(self) -> None:
        write_json_atomic(self.run_dir / RUN_FILE, self.run)


def _judgment(ledger: dict, plan: dict, blocked: list[str], policy: QaPolicy) -> dict:
    try:
        return judge(ledger, plan, blocked, policy)
    except AdherenceMissing as exc:
        raise Rejected(*(f"adherence decision missing for {pair}" for pair in exc.pairs)) from exc


def _published_parts(run: dict) -> list[dict]:
    return (run.get("publication") or {}).get("published_parts", [])


def _dev_status(run: dict, policy: QaPolicy, verdict: str, labels: dict, held: str | None,
                current: str | None) -> DevStatus | None:
    """Dev issue rows when the pinned profile sets tracker.dev_result (absent: preview layout unchanged)."""
    if not policy.dev_result:
        return None
    change = dev_status_change(verdict, policy.dev_result, labels, policy.status_source, held)
    return DevStatus(run["issue"]["dev"], change, current)


def load_context(run_dir: Path, profile: Path, repo: Path, inputs: PreviewInputs) -> _Context:
    """inputs = preview: --not-uploaded / --current-status; other commands: the saved preview."""
    not_uploaded = list(inputs.not_uploaded)
    policy = load_policy(profile, repo)
    run = _checked_run(run_dir)
    require_profile_pin(run, profile)
    checked = checked_ledger(run_dir / LEDGER_FILE, run_dir)
    if checked.report.errors:
        raise Rejected(*(f"ledger rejected: {error}" for error in checked.report.errors))
    if checked.plan is None:
        raise Rejected("plan.yml required: the judge reads areas and waivers")
    ledger, blocked = checked.ledger, checked.report.blocked_reasons
    verdict = evaluate(ledger, blocked, policy, checked.report.commit)
    _same_as_file(run_dir, VERDICT_FILE, verdict, "qa_gate.py --verdict")
    judgment = _judgment(ledger, checked.plan, blocked, policy)
    _same_as_file(run_dir, JUDGMENT_FILE, judgment, "qa_judge.py")
    _judge_allows(run, judgment)
    if run["level"]["effective"] == AUTOMATION_LEVEL:
        problems = selection_problems(run.get("automation"), checked.plan, ledger, policy.runner_none)
        if problems:
            raise Rejected(*problems)
    target = target_of(run["issue"])
    labels_by_key = _labels(repo, policy)
    held = _held_status(run, judgment)
    captures, withheld = captures_of(ledger)
    unknown = [path for path in not_uploaded if path not in {item.path for item in captures}]
    if unknown:
        raise Rejected(*(f"--not-uploaded {path} is not an attachment of the preview" for path in unknown))
    attachments, kept = batch_attachments(captures, not_uploaded, policy.max_per_comment)
    labels = Labels.for_tag(policy.language)
    plan = PublicationPlan(
        run_id=run["run_id"],
        target=target,
        status=status_change(target, verdict["verdict"], policy.status_result, labels_by_key,
                             policy.status_source, held),
        evidence_folder=_evidence_folder(run),
        summary=Summary.from_results(verdict, judgment),
        visibility=policy.comment_visibility,
        pii_masking=policy.pii.describe(),
        attachments=attachments,
        withheld=withheld,
        not_uploaded=kept,
        automation=automation_cell(run),
        current_status=inputs.current_status,
        dev=_dev_status(run, policy, verdict["verdict"], labels_by_key, held, inputs.dev_current_status),
    )
    if plan.status.key and inputs.current_status is None and created_since(run, STATUS_GUARD_SINCE):
        raise Rejected("the preview names a status: pass --current-status <label read with read_issue> "
                       "(the preview shows current -> new)")
    if plan.dev is not None and plan.dev.change.key and plan.dev.current is None:
        raise Rejected("the preview names a dev issue status: pass --dev-current-status <dev issue label read with "
                       "read_issue> (the preview shows current -> new)")
    report = _report_text(run_dir, run, profile, repo, policy.language)
    plan.bodies = comment_bodies(run["run_id"], target.kind, report, attachments[-1].part if attachments else 1,
                                 intro_lines(plan, labels), continued=labels.text("continued"))
    problems = (balance_problems(plan.bodies) + secret_problems(plan.bodies, _secret_values(policy))
                + published_part_problems(plan.bodies, _published_parts(run)))
    if problems:
        raise Rejected(*problems)
    return _Context(run_dir=run_dir, run=run, plan=plan, preview=render_preview(plan), policy=policy)


def _open_pause(ctx: _Context) -> dict | None:
    return next((pause for pause in ctx.run["pauses"] if pause["resolved_at"] is None), None)


def command_preview(ctx: _Context, _args: argparse.Namespace) -> dict:
    ctx.require_unpublished()
    pause = _open_pause(ctx)
    if pause is not None:
        detail = "record the answer first (approval)" if pause["reason"] == PREVIEW_REASON else "answer it first"
        raise Rejected(f"open {pause['reason']} pause: {detail}")
    write_text_atomic(ctx.preview_path, ctx.preview)
    digest = sha256_file(ctx.preview_path)
    ctx.run["pauses"].append({"at": utc_timestamp(), "phase": "Q9", "reason": PREVIEW_REASON,
                              "resolved_at": None, "answer": None, "note": f"preview sha256 {digest}"})
    ctx.save_run()
    return {"preview_file": str(ctx.preview_path), "preview_sha256": digest, "waiting": PREVIEW_REASON}


def command_approval(ctx: _Context, args: argparse.Namespace) -> dict:
    ctx.require_unpublished()
    pause = _open_pause(ctx)
    if pause is None or pause["reason"] != PREVIEW_REASON:
        raise Rejected(f"no open {PREVIEW_REASON} pause: run preview first")
    if args.answer == "approve":
        ctx.require_fresh_preview()
    else:
        ctx.saved_preview()
    if args.answer_text is None and created_since(ctx.run, ANSWER_TEXT_SINCE):
        raise Rejected("--answer-text required: the human's reply to the shown preview, verbatim (never the request "
                       "text; bridge mode: the parent session relays it)")
    digest = sha256_file(ctx.preview_path)
    stamp = utc_timestamp()
    pause.update(resolved_at=stamp, answer=args.answer)
    if args.answer_text is not None:
        pause["answer_text"] = args.answer_text
    publication = ctx.publication()
    publication["approvals"].append({"answer": args.answer, "preview_sha256": digest, "at": stamp})
    ctx.run["publication"] = publication
    ctx.save_run()
    return {"answer": args.answer, "preview_sha256": digest}


def _payload(ctx: _Context, preview: str) -> dict:
    return {
        "run_id": ctx.plan.run_id,
        "preview_sha256": sha256_file(ctx.preview_path),
        "evidence_folder": ctx.plan.evidence_folder,
        **parse_preview(preview),
    }


def _payload_markdown(payload: dict) -> str:
    lines = [f"# Publish payload (offline) — `{payload['run_id']}`", "",
             f"Target: `{payload['target']['issue']}` · preview sha256 `{payload['preview_sha256']}`", ""]
    status = payload["status"]
    lines += [f"Status: `{status['key']}` → `{status['label']}`" if status else f"Status: none — {payload['status_reason']}",
              ""]
    dev = payload["dev_status"]
    if dev:
        lines += [f"Dev status: `{dev['issue']}` `{dev['key']}` → `{dev['label']}`", ""]
    for comment in payload["comments"]:
        files = ", ".join(f"`{item['path']}`" for item in comment["attachments"]) or "none"
        lines += [f"## Comment {comment['part']}", "", f"Attach: {files}", "", comment["body"]]
    return "\n".join(lines)


def command_payload(ctx: _Context, args: argparse.Namespace) -> dict:
    payload = _payload(ctx, ctx.require_approved())
    if args.offline:
        target = ctx.run_dir / PAYLOAD_MD_FILE
        write_text_atomic(target, _payload_markdown(payload))
        payload["payload_file"] = str(target)
    return payload


def _evidence_upload(ctx: _Context, args: argparse.Namespace) -> str:
    """Not-uploaded files must be exactly those the approved preview reports (no silent change). Precedence:
    none (offline) > partial (an upload failed) > withheld (unmasked screenshots kept locally) > not_needed >
    complete."""
    declared = sorted(item.path for item in ctx.plan.not_uploaded)
    if sorted(args.not_uploaded) != declared:
        raise Rejected(f"--not-uploaded must list exactly the files the approved preview reports not uploaded "
                       f"({', '.join(declared) or 'none'}): after a failed upload run preview --not-uploaded, "
                       "ask the human again")
    if args.state == "offline":
        if args.not_uploaded:
            raise Rejected("--not-uploaded with state offline: nothing was uploaded")
        if not (ctx.run_dir / PAYLOAD_MD_FILE).is_file():
            raise Rejected(f"state offline needs {PAYLOAD_MD_FILE} (payload --offline)")
        return "none"
    if args.not_uploaded:
        return "partial"
    if ctx.plan.withheld:
        return "withheld"
    return "complete" if ctx.plan.attachments else "not_needed"


@dataclass(frozen=True)
class _Side:
    """One issue whose result status Q9 may set: payload key, run.json guard key, the *_running it overwrites."""

    name: str
    status_key: str
    guard_key: str
    running: str
    label: str
    guard_since: str | None  # runs created before this version may skip status-check; None = always required


_SIDES = {side.name: side for side in (
    _Side("qa", "status", "status_guard", "qa_running", "QA issue status", STATUS_GUARD_SINCE),
    _Side("dev", "dev_status", "dev_status_guard", "dev_running", "dev issue status", None),
)}


def command_status_check(ctx: _Context, args: argparse.Namespace) -> dict:
    """Guard right before set_issue_status (mirrors the Q1 guard); the decision is recorded for record."""
    side = _SIDES[args.side]
    payload = _payload(ctx, ctx.require_approved())
    status = payload[side.status_key]
    if status is None:
        raise Rejected(f"approved preview names no {side.label} ({payload[side.status_key + '_reason']}): "
                       "nothing to check")
    labels = _labels(Path(args.repo).resolve(), ctx.policy)
    running_key = getattr(ctx.policy, side.running)
    reason = status_guard(args.current_status, labels.get(running_key) if running_key else None,
                          ctx.plan.run_id, args.seen_run, side.running)
    guard = {"current": args.current_status, "decision": "skipped" if reason else "set",
             "reason": reason or f"current status is {side.running}; no newer run: set {status['label']}",
             "preview_sha256": payload["preview_sha256"], "at": utc_timestamp()}
    publication = ctx.publication()
    publication[side.guard_key] = guard
    ctx.run["publication"] = publication
    ctx.save_run()
    return {"side": args.side, "set_status": guard["decision"] == "set", "reason": guard["reason"], "status": status}


def _status_applied(ctx: _Context, payload: dict, state: str, side: _Side) -> bool:
    """Published with a status: status-check of that side must have run on this approved preview (QA side: runs
    0.8.0+; dev side: always, tracker.dev_result is newer)."""
    if state != "published" or payload[side.status_key] is None:
        return False
    guard = ctx.publication().get(side.guard_key)
    if guard is None or guard["preview_sha256"] != payload["preview_sha256"]:
        if side.guard_since is None or created_since(ctx.run, side.guard_since):
            raise Rejected(f"the approved preview names a {side.label}: run status-check (before set_issue_status) "
                           f"first (--side {side.name})")
        return True
    return guard["decision"] == "set"


def _record_parts(ctx: _Context, args: argparse.Namespace, payload: dict, stamp: str) -> None:
    """record --state partial: the parts already posted keep their text in every later preview."""
    if args.state != "partial":
        if args.published_part:
            raise Rejected("--published-part only with --state partial")
        return
    count = len(payload["comments"])
    wrong = [part for part in args.published_part if not 1 <= part <= count]
    if not args.published_part or wrong:
        raise Rejected(f"state partial needs --published-part N for each part posted (1..{count})")
    publication = ctx.publication()
    known = {item["part"]: item for item in publication.get("published_parts", [])}
    for part in sorted(set(args.published_part)):
        known.setdefault(part, {"part": part, "sha256": body_sha256(payload["comments"][part - 1]["body"]),
                                "at": stamp})
    publication["published_parts"] = [known[part] for part in sorted(known)]
    ctx.run["publication"] = publication


def command_record(ctx: _Context, args: argparse.Namespace) -> dict:
    preview = ctx.require_approved()
    evidence_upload = _evidence_upload(ctx, args)
    stamp = utc_timestamp()
    payload = _payload(ctx, preview)
    _record_parts(ctx, args, payload, stamp)
    status_applied = _status_applied(ctx, payload, args.state, _SIDES["qa"])
    dev_status_applied = _status_applied(ctx, payload, args.state, _SIDES["dev"])
    result = {
        "run_id": ctx.plan.run_id,
        "preview_sha256": payload["preview_sha256"],
        "state": args.state,
        "evidence_upload": evidence_upload,
        "not_uploaded": list(args.not_uploaded),
        "note_ids": list(args.note_id),
        "target": payload["target"],
        "status": payload["status"],
        "status_applied": status_applied,
        "dev_status": payload["dev_status"],
        "dev_status_applied": dev_status_applied,
        "published_parts": [item["part"] for item in ctx.publication().get("published_parts", [])],
        "at": stamp,
    }
    publication = ctx.publication()
    publication["outcome"] = {"state": args.state, "evidence_upload": evidence_upload, "at": stamp}
    if evidence_upload == "withheld":
        result["withheld"] = publication["outcome"]["withheld"] = [item.path for item in ctx.plan.withheld]
    ctx.run["publication"] = publication
    write_json_atomic(ctx.run_dir / PUBLISH_FILE, result)
    ctx.save_run()
    return result


_COMMANDS = {
    "preview": command_preview,
    "approval": command_approval,
    "payload": command_payload,
    "status-check": command_status_check,
    "record": command_record,
}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("publish_plan").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation Q9 approval + publication guard (posts nothing)")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in _COMMANDS:
        sub = commands.add_parser(name)
        sub.add_argument("--run-dir", required=True, metavar="RUN_DIR")
        sub.add_argument("--profile", required=True, metavar="PROFILE_MD")
        sub.add_argument("--repo", default=".", help="repo root for tracker.status_source")
        if name in ("preview", "record"):
            sub.add_argument("--not-uploaded", action="append", default=[], metavar="PATH",
                             help="file whose upload failed (preview: exclude + report; record: must match preview)")
        if name in ("preview", "status-check"):
            sub.add_argument("--current-status", required=name == "status-check", metavar="LABEL",
                             help="status label just read (read_issue): QA issue; status-check: the --side issue")
        if name == "preview":
            sub.add_argument("--dev-current-status", metavar="LABEL",
                             help="dev issue status label just read (read_issue); when tracker.dev_result names one")
        if name == "status-check":
            sub.add_argument("--side", choices=tuple(_SIDES), default="qa",
                             help="qa (default): QA issue / status; dev: dev issue / dev_status")
            sub.add_argument("--seen-run", action="append", default=[], metavar="RUN_ID",
                             help="run id of every ns-qa:run= marker in the issue comments")
        if name == "approval":
            sub.add_argument("--answer", required=True, choices=ANSWERS)
            sub.add_argument("--answer-text", metavar="TEXT",
                             help="the human's reply to the shown preview, verbatim (runs created by 0.12.0+)")
        if name == "payload":
            sub.add_argument("--offline", action="store_true", help="MCP unavailable: also write publish-payload.md")
        if name == "record":
            sub.add_argument("--state", required=True, choices=("published", "partial", "offline"))
            sub.add_argument("--published-part", action="append", default=[], type=int, metavar="N",
                             help="--state partial: comment part already posted (add_issue_comment failed after it)")
            sub.add_argument("--note-id", action="append", default=[], metavar="ID")
        add_verbose(sub)
    return parser.parse_args(argv)


# Compact output: the essentials the next step needs (payload stays whole: the agent posts it).
_SUMMARY_KEYS = {
    "preview": ("preview_file", "preview_sha256", "waiting"),
    "approval": ("answer", "preview_sha256"),
    "status-check": ("side", "set_status", "reason"),
    "record": ("state", "evidence_upload", "not_uploaded", "withheld", "note_ids", "status_applied",
               "dev_status_applied", "published_parts"),
}


def _output(args: argparse.Namespace, result: dict | None) -> Output:
    output = Output("publish_plan", verbose=args.verbose, errors_dir=Path(args.run_dir))
    if result is None or args.command not in _SUMMARY_KEYS:
        return output
    output.summary = {key: result[key] for key in _SUMMARY_KEYS[args.command] if key in result}
    output.wrote = [result[key] for key in ("preview_file", "payload_file") if key in result]
    if args.command == "record":
        output.wrote = [str(Path(args.run_dir) / PUBLISH_FILE), str(Path(args.run_dir) / RUN_FILE)]
    if args.command == "status-check":
        output.wrote = [str(Path(args.run_dir) / RUN_FILE)]
    return output


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    result = None
    try:
        run_dir = Path(args.run_dir)
        inputs = (PreviewInputs(tuple(args.not_uploaded), args.current_status, args.dev_current_status)
                  if args.command == "preview" else saved_inputs(run_dir))
        ctx = load_context(run_dir, Path(args.profile), Path(args.repo).resolve(), inputs)
        result = _COMMANDS[args.command](ctx, args)
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": exc.errors}
    except SchemaLiteError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"bundled schema unsupported: {exc}"]}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"ok": False, "errors": exc.errors}
    except OSError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"write failed: {exc.strerror or exc}"]}
    else:
        code, payload = EXIT_OK, {"ok": True, "errors": [], **result}
    _output(args, result).emit({"command": args.command, **payload})
    return code


if __name__ == "__main__":
    sys.exit(main())
