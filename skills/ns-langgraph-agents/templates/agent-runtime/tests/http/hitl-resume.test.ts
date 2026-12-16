import { describe, expect, it } from "vitest";
import { AGENT_ERROR } from "../../src/shared/error-codes.js";
import {
  alwaysEscalateEffective,
  assertHitlResumeApprover,
  buildHitlResumePayload,
  canonicalDecisionOutcome,
  hitlTurnDecisionEvent,
  HitlResumeError,
  interruptRequiresApprover,
  resolveHitlDecision,
} from "../../src/http/hitl-resume.js";

describe("assertHitlResumeApprover", () => {
  it("rejects always-escalate resume without approver identity", () => {
    expect(() =>
      assertHitlResumeApprover({
        decision: "approve",
        always_escalate: true,
      }),
    ).toThrow(HitlResumeError);
    try {
      assertHitlResumeApprover({ always_escalate: true, approver_id: "x" });
    } catch (err) {
      expect(err).toBeInstanceOf(HitlResumeError);
      expect((err as HitlResumeError).code).toBe(
        AGENT_ERROR.HITL_APPROVER_REQUIRED,
      );
    }
  });

  it("accepts always-escalate when approver_id and approver_role are set", () => {
    expect(() =>
      assertHitlResumeApprover({
        always_escalate: true,
        approver_id: "user-123",
        approver_role: "regulatory-reviewer",
      }),
    ).not.toThrow();
  });

  it("does not require approver when always_escalate is not true", () => {
    expect(() =>
      assertHitlResumeApprover({ decision: "approve" }),
    ).not.toThrow();
  });
});

describe("interruptRequiresApprover", () => {
  const alwaysEscalateInterrupt = {
    tasks: [
      {
        interrupts: [
          { value: { kind: "tool_approval", always_escalate: true } },
        ],
      },
    ],
  };

  it("treats interrupt always_escalate as required even if body omits the flag", () => {
    expect(interruptRequiresApprover(alwaysEscalateInterrupt)).toBe(true);
    expect(
      alwaysEscalateEffective({ decision: "approve" }, alwaysEscalateInterrupt),
    ).toBe(true);
    expect(() =>
      assertHitlResumeApprover({
        decision: "approve",
        always_escalate: alwaysEscalateEffective(
          { decision: "approve" },
          alwaysEscalateInterrupt,
        ),
      }),
    ).toThrow(HitlResumeError);
  });

  it("does not require approver when interrupt is not always-escalate", () => {
    const midBand = {
      interrupts: [{ value: { kind: "tool_approval", always_escalate: false } }],
    };
    expect(interruptRequiresApprover(midBand)).toBe(false);
  });
});

describe("buildHitlResumePayload", () => {
  it("maps approve to canonical approved and keeps outer identity over nested resume", () => {
    const payload = buildHitlResumePayload(
      {
        decision: "approve",
        approver_id: "user-123",
        approver_role: "regulatory-reviewer",
        resume: { decision: "approve", foo: 1 },
      },
      true,
    );
    expect(payload.decision).toBe("approved");
    expect(payload.approver_id).toBe("user-123");
    expect(payload.approver_role).toBe("regulatory-reviewer");
    expect(payload.always_escalate).toBe(true);
    expect(payload.foo).toBe(1);
  });

  it("uses outer body.decision as SoT when nested resume disagrees", () => {
    const body = {
      decision: "reject",
      approver_id: "user-123",
      approver_role: "regulatory-reviewer",
      resume: { decision: "approve" },
    };
    const payload = buildHitlResumePayload(body, true);
    expect(payload.decision).toBe("rejected");
    expect(
      hitlTurnDecisionEvent(payload, new Date("2026-09-07T00:00:00.000Z"))
        .decision_outcome,
    ).toBe("rejected");
  });
});

describe("canonicalDecisionOutcome", () => {
  it("normalizes approve/reject", () => {
    expect(canonicalDecisionOutcome("approve")).toBe("approved");
    expect(canonicalDecisionOutcome("reject")).toBe("rejected");
  });

  it("never turns a missing or unknown decision into an approval", () => {
    expect(canonicalDecisionOutcome(undefined)).toBe("rejected");
    expect(canonicalDecisionOutcome("yes please")).toBe("rejected");
  });
});

describe("resolveHitlDecision", () => {
  const gate = (...ids: string[]) => ({
    kind: "k",
    question: "?",
    options: ids.map((id) => ({ id, label: id.toUpperCase() })),
  });

  it("keeps an extra option offered by an approval gate", () => {
    expect(
      resolveHitlDecision({ decision: "edit" }, gate("approved", "rejected", "edit")),
    ).toMatchObject({ decision: "edit", outcome: "answered" });
  });

  it("accepts free text only on question gates", () => {
    expect(resolveHitlDecision({ answer: " last year " }, gate("a", "b"))).toEqual({
      decision: "answered",
      outcome: "answered",
      answer: "last year",
    });
    expect(
      resolveHitlDecision({ answer: "ok go" }, gate("approved", "rejected")).outcome,
    ).toBe("rejected");
  });
});
