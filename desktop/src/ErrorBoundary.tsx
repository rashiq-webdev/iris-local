import { Component, type ReactNode } from "react";
import { BRAND } from "./branding";

/** A rendering error shows what went wrong and a way back, never a blank window. */
export default class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="onboarding">
        <div className="card wide">
          <h1>Something went wrong in {BRAND.desktopApp}</h1>
          <pre className="summary">{String(this.state.error.stack ?? this.state.error.message)}</pre>
          <p className="muted">{BRAND.assistant} itself is still running; this only affects this window.</p>
          <button className="primary" onClick={() => window.location.reload()}>
            Reload
          </button>
        </div>
      </div>
    );
  }
}
