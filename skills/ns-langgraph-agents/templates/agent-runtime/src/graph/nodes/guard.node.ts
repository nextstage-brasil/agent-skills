import { RemoveMessage, type BaseMessage } from "@langchain/core/messages";
import type { RunnableConfig } from "@langchain/core/runnables";
import type { AgentStateType } from "../../state.js";
import { guardMessage } from "../../conversation/presentation/guard-message.js";
import { AGENT_ERROR } from "../../shared/error-codes.js";
import {
  readLocaleHint,
  resolveConversationLocale,
} from "../../shared/locale.js";
import { classifyInput, type GuardVerdict } from "../guard/classify.js";
import { readGuardMode, type GuardMode } from "../guard/mode.js";

const CONTEXT_MESSAGES = 4;
const CONTEXT_MESSAGE_MAX_CHARS = 500;

function textOf(message: BaseMessage): string {
  return typeof message.content === "string" ? message.content : "";
}

/**
 * Entry guard: resets turn channels, resolves locale, classifies the input when
 * AGENT_GUARD_MODE is on. A refused message leaves the thread so it cannot steer later turns.
 */
export async function guardNode(
  state: AgentStateType,
  config?: RunnableConfig,
): Promise<Partial<AgentStateType>> {
  const humanTexts = state.messages
    .filter((m) => m._getType() === "human")
    .map(textOf)
    .filter((t) => t.trim().length > 0);
  const localeRes = resolveConversationLocale({
    texts: humanTexts.slice(-4),
    localeHint: readLocaleHint(
      config?.configurable as Record<string, unknown> | undefined,
    ),
  });

  return {
    guardRoute: "agent",
    guardVerdict: null,
    turnDecisions: [],
    errorCode: null,
    responseMarkdown: null,
    externalError: null,
    executionPlan: null,
    executionResults: [],
    analystStatus: null,
    analystIteration: 0,
    analystNarration: [],
    analysis: null,
    dataBundle: null,
    discoveryBrief: null,
    paint: null,
    render_spec: null,
    memoryOps: [],
    memoryNotices: [],
    turnLocale: localeRes.locale,
    turnCurrency: localeRes.currency ?? null,
    ...(await screenInput(state.messages, localeRes.locale)),
  };
}

async function screenInput(
  messages: BaseMessage[],
  locale: string | null,
): Promise<Partial<AgentStateType>> {
  const mode = readGuardMode();
  const last = messages.at(-1);
  if (mode === "off" || last?._getType() !== "human") {
    return {};
  }
  const verdict = await classifyInput({
    input: textOf(last),
    context: messages
      .slice(-1 - CONTEXT_MESSAGES, -1)
      .map((m) => `${m._getType()}: ${textOf(m).slice(0, CONTEXT_MESSAGE_MAX_CHARS)}`)
      .join("\n"),
  });
  return applyVerdict(verdict, mode, last, locale);
}

function applyVerdict(
  verdict: GuardVerdict,
  mode: GuardMode,
  message: BaseMessage,
  locale: string | null,
): Partial<AgentStateType> {
  if (verdict.decision === "continue") {
    return {};
  }
  const unavailable = verdict.decision === "unavailable";
  if (unavailable && mode === "fail-open") {
    return {
      turnDecisions: [
        {
          route: "guard",
          outcome: "unavailable_fail_open",
          notes: { reason: verdict.reason },
        },
      ],
    };
  }
  const category = unavailable ? "unavailable" : verdict.category;
  return {
    guardRoute: "respond",
    // Reaches the client: the technical cause of an outage stays in turnDecisions.
    guardVerdict: {
      category,
      reason: unavailable ? "classifier_unavailable" : verdict.reason,
    },
    errorCode: unavailable
      ? AGENT_ERROR.GUARD_UNAVAILABLE
      : AGENT_ERROR.GUARD_BLOCKED,
    responseMarkdown: guardMessage(unavailable ? "unavailable" : "blocked", locale),
    messages: message.id ? [new RemoveMessage({ id: message.id })] : [],
    turnDecisions: [
      { route: "guard", outcome: "refused", notes: { category, reason: verdict.reason } },
    ],
  };
}

export function routeAfterGuard(
  state: AgentStateType,
): "context_manager" | "respond" {
  return state.guardRoute === "respond" ? "respond" : "context_manager";
}
