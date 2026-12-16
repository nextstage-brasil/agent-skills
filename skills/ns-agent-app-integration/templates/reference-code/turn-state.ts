/**
 * UI state of the running turn, as a pure reducer. Components render it and keep no flags of their own.
 */

export type Interrupt = {
  kind: string;
  question: string;
  options: { id: string; label: string; detail?: string }[];
};

export type TurnPhase = "idle" | "thinking" | "responding" | "waiting";

export type TurnState = {
  conversationId: string | null;
  phase: TurnPhase;
  /** One line, overwritten in place. Null: the UI shows its generic text. */
  status: string | null;
  /** Cumulative answer text. */
  answer: string;
  interrupt: Interrupt | null;
  errorCode: string | null;
};

export type TurnEnvelope = {
  status: string;
  message: string;
  error_code: string | null;
  interrupt?: Interrupt;
};

export type TurnEvent =
  | { type: "opened"; conversationId: string | null; pendingInterrupt: Interrupt | null }
  | { type: "sent"; conversationId: string }
  | { type: "envelope"; conversationId: string; envelope: TurnEnvelope };

export const IDLE: TurnState = {
  conversationId: null,
  phase: "idle",
  status: null,
  answer: "",
  interrupt: null,
  errorCode: null,
};

function applyEnvelope(state: TurnState, envelope: TurnEnvelope): TurnState {
  switch (envelope.status) {
    case "thinking":
    case "accessing_data":
    case "tool_started":
    case "tool_finished":
      return state.phase === "responding"
        ? state
        : { ...state, phase: "thinking", status: envelope.message || state.status };
    case "response_streaming":
      return { ...state, phase: "responding", status: null, answer: envelope.message };
    case "completed":
      return {
        ...state,
        phase: "idle",
        status: null,
        answer: envelope.message || state.answer,
        errorCode: envelope.error_code,
      };
    case "interrupted":
      return {
        ...state,
        phase: "waiting",
        status: null,
        answer: envelope.message,
        interrupt: envelope.interrupt ?? null,
      };
    case "failed":
    case "cancelled":
      return {
        ...state,
        phase: "idle",
        status: null,
        answer: "",
        errorCode: envelope.error_code,
      };
    default:
      return state;
  }
}

export function turnReducer(state: TurnState, event: TurnEvent): TurnState {
  switch (event.type) {
    case "opened":
      return {
        ...IDLE,
        conversationId: event.conversationId,
        phase: event.pendingInterrupt ? "waiting" : "idle",
        interrupt: event.pendingInterrupt,
      };
    case "sent":
      return { ...IDLE, conversationId: event.conversationId, phase: "thinking" };
    case "envelope":
      // The user opened another conversation while this one was still streaming.
      return event.conversationId === state.conversationId
        ? applyEnvelope(state, event.envelope)
        : state;
  }
}

export function isTurnRunning(state: TurnState): boolean {
  return state.phase === "thinking" || state.phase === "responding";
}
