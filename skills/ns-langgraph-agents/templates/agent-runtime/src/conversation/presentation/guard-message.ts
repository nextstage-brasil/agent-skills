import { isPtLocale } from "../../shared/locale.js";

/** Product forks adapt the wording; keep the two cases distinct. */
export function guardMessage(
  kind: "blocked" | "unavailable",
  locale?: string | null,
): string {
  const pt = isPtLocale(locale);
  if (kind === "unavailable") {
    return pt
      ? "Não consegui verificar sua mensagem agora. Tente novamente em instantes."
      : "I could not check your message right now. Please try again shortly.";
  }
  return pt
    ? "Não posso ajudar com esse pedido."
    : "I can't help with that request.";
}
