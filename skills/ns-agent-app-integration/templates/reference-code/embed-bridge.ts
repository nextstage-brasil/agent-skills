/**
 * The only postMessage door between the host page and the embedded chat.
 * Both sides use it; each declares the messages it accepts, with a payload check per type.
 */

type Validator<T> = (payload: unknown) => payload is T;

export type Accepted<In extends Record<string, unknown>> = {
  [Type in keyof In]: {
    validate: Validator<In[Type]>;
    handle: (payload: In[Type]) => void;
  };
};

type Wire = { channel: string; type: string; payload: unknown };

type MessageSource = {
  addEventListener: (type: "message", listener: (event: MessageEvent) => void) => void;
  removeEventListener: (type: "message", listener: (event: MessageEvent) => void) => void;
};

function isWire(data: unknown, channel: string): data is Wire {
  const wire = data as Partial<Wire> | null;
  return (
    typeof wire === "object" &&
    wire !== null &&
    wire.channel === channel &&
    typeof wire.type === "string"
  );
}

export function createBridge<
  Out extends Record<string, unknown>,
  In extends Record<string, unknown>,
>(params: {
  self: MessageSource;
  /** Read on every use: an iframe changes its window when it reloads. */
  peer: () => Pick<Window, "postMessage"> | null;
  /** Exact origin of the peer. Never "*". */
  origin: string;
  channel: string;
  accept: Accepted<In>;
  /** True on the host side: messages wait until the panel calls markReady. */
  queueUntilReady?: boolean;
}) {
  const { self, peer, origin, channel, accept } = params;
  let ready = !params.queueUntilReady;
  let queue: Wire[] = [];

  const post = (wire: Wire) => peer()?.postMessage(wire, origin);

  const listener = (event: MessageEvent) => {
    if (event.origin !== origin || event.source !== peer()) return;
    if (!isWire(event.data, channel)) return;
    const { type, payload } = event.data;
    if (!Object.hasOwn(accept, type)) return;
    const { validate, handle } = accept[type as keyof In];
    if (validate(payload)) handle(payload);
  };
  self.addEventListener("message", listener);

  return {
    send<Type extends keyof Out & string>(type: Type, payload: Out[Type]): void {
      const wire: Wire = { channel, type, payload };
      if (ready) {
        post(wire);
        return;
      }
      // Only the latest value of each type matters to a panel that has not loaded yet.
      queue = [...queue.filter((queued) => queued.type !== type), wire];
    },
    markReady(): void {
      ready = true;
      queue.forEach(post);
      queue = [];
    },
    dispose(): void {
      self.removeEventListener("message", listener);
      queue = [];
    },
  };
}
