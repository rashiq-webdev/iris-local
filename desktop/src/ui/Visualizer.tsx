import { useEffect, useRef, useState } from "react";
import { savedReducedMotion } from "../theme";

const states = {
  "": "idle",
  "Listening…": "listening",
  "Say yes or no…": "listening",
  "Thinking…": "thinking",
  "Checking your answer…": "thinking",
  "Waiting for your approval…": "thinking",
  "Asking you…": "speaking",
  "Speaking…": "speaking",
} as const;

export type CallStatus = keyof typeof states;

export function visualizerState(inCall: boolean, status: CallStatus) {
  return inCall ? states[status] : "idle";
}

export function useStaticIndicator(inCall: boolean, appReduced: boolean, systemReduced: boolean) {
  return !inCall || appReduced || systemReduced;
}

const appearance = {
  idle: { color: "--muted", label: "Idle", radius: 10, dash: [] },
  listening: { color: "--accent", label: "Listening", radius: 14, dash: [] },
  thinking: { color: "--warn", label: "Thinking", radius: 13, dash: [3, 4] },
  speaking: { color: "--ok", label: "Speaking", radius: 16, dash: [] },
};

const size = 52;
const frameInterval = 1000 / 30;
const motionQuery = "(prefers-reduced-motion: reduce)";

function staticIndicator(inCall: boolean) {
  const appReduced = document.documentElement.dataset.motion === "reduced" || savedReducedMotion();
  return useStaticIndicator(inCall, appReduced, window.matchMedia?.(motionQuery).matches ?? false);
}

interface Props {
  inCall: boolean;
  status: CallStatus;
  readLevel: (source: "mic" | "playback") => number;
}

export default function Visualizer({ inCall, status, readLevel }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [still, setStill] = useState(() => typeof window === "undefined" || staticIndicator(inCall));
  const [canvasAvailable, setCanvasAvailable] = useState(true);
  const state = visualizerState(inCall, status);
  const { color, label, radius, dash } = appearance[state];
  const animate = inCall && !still && canvasAvailable;

  useEffect(() => {
    const media = window.matchMedia?.(motionQuery);
    const update = () => setStill(staticIndicator(inCall));
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-motion"] });
    media?.addEventListener("change", update);
    update();
    return () => {
      observer.disconnect();
      media?.removeEventListener("change", update);
    };
  }, [inCall]);

  useEffect(() => {
    const element = canvas.current;
    if (!animate || !element) return;
    const context = element.getContext("2d");
    if (!context) {
      setCanvasAvailable(false);
      return;
    }
    const pixels = Math.round(size * (window.devicePixelRatio || 1));
    element.width = element.height = pixels;
    context.scale(pixels / size, pixels / size);

    let frame = 0;
    let lastDraw = -Infinity;
    let smoothed = 0;
    const stop = () => {
      cancelAnimationFrame(frame);
      frame = 0;
    };
    const draw = (now: number) => {
      frame = 0;
      if (document.visibilityState !== "visible") return;
      if (staticIndicator(inCall)) {
        setStill(true);
        return;
      }
      if (now - lastDraw >= frameInterval) {
        lastDraw = now;
        const level = state === "listening" ? readLevel("mic") : state === "speaking" ? readLevel("playback") : 0;
        const target = Math.min(1, Math.max(0, level));
        smoothed += (target - smoothed) * (target > smoothed ? 0.65 : 0.22);
        const pulse = state === "thinking" ? Math.sin(now / 650) : 0;
        const ink = getComputedStyle(element).getPropertyValue(color).trim();
        context.clearRect(0, 0, size, size);
        context.strokeStyle = ink;
        context.fillStyle = ink;
        context.lineWidth = 2;
        context.setLineDash(dash);
        context.beginPath();
        context.arc(size / 2, size / 2, radius + pulse + smoothed * 8, 0, Math.PI * 2);
        context.stroke();
        context.globalAlpha = 0.22 + smoothed * 0.35;
        context.beginPath();
        context.arc(size / 2, size / 2, radius * 0.45 + smoothed * 5, 0, Math.PI * 2);
        context.fill();
        context.globalAlpha = 1;
      }
      frame = requestAnimationFrame(draw);
    };
    const syncVisibility = () => {
      stop();
      if (document.visibilityState === "visible") {
        smoothed = 0;
        frame = requestAnimationFrame(draw);
      }
    };
    document.addEventListener("visibilitychange", syncVisibility);
    syncVisibility();
    return () => {
      stop();
      document.removeEventListener("visibilitychange", syncVisibility);
    };
  }, [animate, inCall, state, readLevel, color, radius, dash]);

  return (
    <div role="status" className="small" style={{ display: "flex", alignItems: "center", gap: "0.5rem", color: `var(${color})` }}>
      {animate ? (
        <canvas ref={canvas} width={size} height={size} style={{ width: size, height: size }} aria-hidden="true" />
      ) : (
        <span aria-hidden="true" style={{ width: size, height: size, display: "grid", placeItems: "center" }}>
          <span style={{ width: radius * 2, height: radius * 2, border: `2px ${dash.length ? "dashed" : "solid"}`, borderRadius: "50%" }} />
        </span>
      )}
      <span>{inCall && status ? status : label}</span>
    </div>
  );
}
