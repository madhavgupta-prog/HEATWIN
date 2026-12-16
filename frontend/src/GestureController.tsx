import { useEffect, useRef, useState } from "react";
import { Hand } from "lucide-react";
import { parseGestureMessage, type GestureMessage } from "./gestureMessages";

const WS_URL = "ws://127.0.0.1:8765";
const STORAGE_KEY = "heatwin-gestures-enabled";

export type GestureHandlers = {
  onController: (value: "P" | "PI" | "PID") => void;
  onSetpoint: (value: number) => void;
  onApply: () => void;
  onPlayPause: () => void;
  onReset: () => void;
};

type BadgeState =
  | { state: "off" }
  | { state: "offline" }
  | { state: "connected"; hand: boolean; gesture: string; hold: number };

const badgeStyle: React.CSSProperties = {
  position: "absolute",
  top: 40 /* directly above the .viewport-tools row (which sits at top:69) */,
  right: 8,
  zIndex: 20,
  display: "flex",
  alignItems: "center",
  gap: 6,
  fontSize: 11,
  lineHeight: 1.2,
  padding: "4px 8px",
  borderRadius: 10,
  background: "rgba(38, 62, 55, 0.85)",
  color: "#f3f6f2",
  border: "1px solid rgba(255,255,255,0.25)",
  maxWidth: "min(46vw, 260px)",
  whiteSpace: "nowrap",
  overflow: "hidden",
};

const holdBarBase: React.CSSProperties = {
  height: 3,
  flex: "0 1 60px",
  background: "rgba(255,255,255,0.2)",
  borderRadius: 2,
  overflow: "hidden",
};

function Badge({
  badge,
  lastEvent,
}: {
  badge: BadgeState;
  lastEvent: string | null;
}) {
  let text = "Gestures off";
  let accent = "#9ba49c";
  let bar: number | null = null;
  if (badge.state === "offline") {
    text = "Gesture server offline (retrying…)";
    accent = "#cf7950";
  } else if (badge.state === "connected") {
    if (badge.hand) {
      text = `Hand seen: ${badge.gesture}`;
      accent = "#8ad4b5";
      bar = badge.hold;
    } else {
      text = "Connected — no hand";
      accent = "#79ae9a";
    }
  }
  return (
    <div
      className="gesture-badge"
      style={badgeStyle}
      title="Webcam gesture control (gesture server on ws://127.0.0.1:8765)"
      aria-live="polite"
      aria-label={`Gesture control: ${text}${lastEvent ? `, last event ${lastEvent}` : ""}`}
      role="status"
    >
      <span
        style={{
          width: 7,
          height: 7,
          borderRadius: "50%",
          background: accent,
          flexShrink: 0,
        }}
        aria-hidden
      />
      <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
        {text}
      </span>
      {bar !== null && bar > 0 && (
        <span style={holdBarBase} aria-hidden>
          <span
            style={{
              display: "block",
              height: "100%",
              width: `${Math.round(bar * 100)}%`,
              background: "#8ad4b5",
            }}
          />
        </span>
      )}
      {lastEvent && (
        <span
          style={{ color: "#d58d65", flexShrink: 0 }}
          aria-label={`Last gesture event: ${lastEvent}`}
        >
          {lastEvent}
        </span>
      )}
    </div>
  );
}

export default function GestureController({
  enabled,
  onToggle,
  handlers,
}: {
  enabled: boolean;
  onToggle: (next: boolean) => void;
  handlers: GestureHandlers;
}) {
  const [badge, setBadge] = useState<BadgeState>({ state: "off" });
  const [lastEvent, setLastEvent] = useState<string | null>(null);
  // refs so the WebSocket callback always sees fresh handlers and never
  // duplicates sockets under StrictMode double-mount
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;
  const socketRef = useRef<WebSocket | null>(null);
  const retryTimerRef = useRef<number | null>(null);
  const retryDelayRef = useRef(2000);
  const lastEventTimerRef = useRef<number | null>(null);

  const showLastEvent = (label: string) => {
    setLastEvent(label);
    if (lastEventTimerRef.current !== null) {
      window.clearTimeout(lastEventTimerRef.current);
    }
    lastEventTimerRef.current = window.setTimeout(
      () => setLastEvent(null),
      2000,
    );
  };

  useEffect(() => {
    if (!enabled) {
      setBadge({ state: "off" });
      return;
    }
    let cancelled = false;
    let mySocket: WebSocket | null = null;

    const handleMessage = (raw: string) => {
      const msg: GestureMessage | null = parseGestureMessage(raw);
      if (!msg) return;
      const h = handlersRef.current;
      switch (msg.kind) {
        case "controller":
          h.onController(msg.value);
          showLastEvent(msg.value);
          break;
        case "setpoint":
          h.onSetpoint(msg.value);
          showLastEvent(`Setpoint ${msg.value.toFixed(1)}`);
          break;
        case "apply":
          h.onApply();
          showLastEvent("Applied");
          break;
        case "playpause":
          h.onPlayPause();
          showLastEvent("Play/Pause");
          break;
        case "reset":
          h.onReset();
          showLastEvent("Reset");
          break;
        case "status":
          setBadge({
            state: "connected",
            hand: msg.hand,
            gesture: msg.gesture,
            hold: msg.hold,
          });
          break;
      }
    };

    const clearRetry = () => {
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
    };

    const scheduleRetry = () => {
      if (cancelled) return;
      const delay = Math.max(retryDelayRef.current, 5000);
      retryTimerRef.current = window.setTimeout(() => {
        retryDelayRef.current = Math.max(retryDelayRef.current, 5000);
        connect();
      }, delay);
    };

    const connect = () => {
      if (cancelled) return;
      try {
        const socket = new WebSocket(WS_URL);
        mySocket = socket;
        socketRef.current = socket;
        socket.onopen = () => {
          retryDelayRef.current = 2000;
          setBadge({
            state: "connected",
            hand: false,
            gesture: "none",
            hold: 0,
          });
        };
        socket.onmessage = (event) => {
          if (typeof event.data === "string") handleMessage(event.data);
        };
        socket.onerror = () => {
          // swallow quietly; onclose drives the retry/backoff
        };
        socket.onclose = () => {
          if (socketRef.current === socket) socketRef.current = null;
          if (!cancelled) {
            setBadge({ state: "offline" });
            scheduleRetry();
          }
        };
      } catch {
        // construction can throw in odd environments; retry quietly
        if (!cancelled) {
          setBadge({ state: "offline" });
          scheduleRetry();
        }
      }
    };

    connect();
    return () => {
      cancelled = true;
      clearRetry();
      if (mySocket) {
        mySocket.onclose = null;
        mySocket.onerror = null;
        mySocket.onmessage = null;
        mySocket.onopen = null;
        try {
          mySocket.close();
        } catch {
          /* ignore */
        }
      }
      if (socketRef.current === mySocket) socketRef.current = null;
    };
  }, [enabled]);

  // clear the last-event timer on unmount
  useEffect(
    () => () => {
      if (lastEventTimerRef.current !== null) {
        window.clearTimeout(lastEventTimerRef.current);
      }
    },
    [],
  );

  const CHEATSHEET =
    "1/2/3 fingers: P/PI/PID - pinch + move: setpoint - thumbs-up: apply - open palm: play/pause - fist: reset";

  return (
    <>
      <button
        className={
          enabled
            ? "viewport-tools-button gesture-toggle on"
            : "viewport-tools-button gesture-toggle"
        }
        onClick={() => {
          const next = !enabled;
          onToggle(next);
          try {
            if (next) localStorage.setItem(STORAGE_KEY, "1");
            else localStorage.removeItem(STORAGE_KEY);
          } catch {
            /* storage unavailable */
          }
        }}
        aria-pressed={enabled}
        aria-label={
          enabled
            ? "Disable gesture control. " + CHEATSHEET
            : "Enable gesture control. " + CHEATSHEET
        }
        title={CHEATSHEET}
      >
        <Hand size={13} aria-hidden />
        Gestures
      </button>
      <Badge badge={badge} lastEvent={lastEvent} />
    </>
  );
}
