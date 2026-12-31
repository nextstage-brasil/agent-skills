#!/usr/bin/env python3
"""Bind a `Delivery Review: Approved` verdict to its AC proof, findings and code review.

write  run prove_ac and review_gate, check the code receipt, store a judge receipt, print the lines to report
hook   Claude Code Stop hook: block an Approved delivery verdict without a valid judge receipt
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

# The hook runs after every reply: leave no __pycache__ in installed skills.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ns-reviewer" / "scripts"))

import prove_ac  # noqa: E402
import review_gate  # noqa: E402
import review_receipt  # noqa: E402  (sibling skill, declared in depends)
from review_receipt import ReceiptError  # noqa: E402


def ac_proof_line(ac: dict) -> str:
    """Says how much was proven, so an empty or missing AC source never reads as a pass."""
    if ac["source"] is None:
        status = "n/a (no AC source)"
    elif ac["lines"] == 0:
        status = f"n/a (no AC line in {ac['source']})"
    elif ac["scored"] == 0:
        status = f"not proven (0 of {ac['lines']} AC lines have tokens)"
    else:
        status = f"pass ({ac['scored']} of {ac['lines']} AC lines checked)"
    return f"AC proof: {status}"


def prove_acceptance(args: argparse.Namespace) -> str:
    try:
        proof = prove_ac.prove(args)
    except prove_ac.ProofError as error:
        raise ReceiptError(f"prove_ac did not run: {error}") from error
    if proof["missing"]:
        lines = [f"{item['path']}:{item['line']} {', '.join(item['tokens'])}" for item in proof["missing"]]
        raise ReceiptError("prove_ac rejected, not found in repo:\n" + "\n".join(lines))
    return ac_proof_line(proof["ac"])


def verify_judge_receipt(root: Path, receipt_id: str, message: str) -> None:
    receipt = review_receipt.load_receipt(root, receipt_id, "ac_proof")
    if receipt["ac_proof"] not in message:
        raise ReceiptError(f"report must carry the line `{receipt['ac_proof']}`")
    review_receipt.verify_receipt(root, receipt["code_receipt"])


DELIVERY_GATE = review_receipt.Gate(
    name="Delivery",
    receipt_label="Judge receipt",
    verify=verify_judge_receipt,
    advice="Read the ns-judge SKILL.md, run the judge after the code review, and copy the lines judge_receipt.py prints",
)


def write_judge_receipt(root: Path, args: argparse.Namespace) -> str:
    try:
        content = args.findings.read_bytes()
        payload = json.loads(content)
    except (OSError, ValueError) as error:
        raise ReceiptError(str(error)) from error
    if not isinstance(payload, dict) or payload.get("verdict") != "Approved":
        raise ReceiptError("only an Approved verdict gets a receipt")
    errors = review_gate.validate(payload, root)
    if errors:
        raise ReceiptError("\n".join(errors))
    review_receipt.verify_receipt(root, args.code_receipt)
    ac_proof = prove_acceptance(args)
    receipt_id = review_receipt.store_receipt(
        root,
        {"code_receipt": args.code_receipt, "findings": hashlib.sha256(content).hexdigest(), "ac_proof": ac_proof},
    )
    return f"{ac_proof}\n{DELIVERY_GATE.receipt_label}: {receipt_id} @ {root}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("write")
    write.add_argument("findings", type=Path)
    write.add_argument("--code-receipt", required=True, help="ID printed by review_receipt.py write")
    prove_ac.add_proof_arguments(write)
    commands.add_parser("hook")
    args = parser.parse_args(argv)
    if args.command == "hook":
        return review_receipt.run_hook(DELIVERY_GATE)
    try:
        root = review_receipt.repo_root(Path(args.repo))
        args.repo = str(root)
        print(write_judge_receipt(root, args))
    except ReceiptError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
