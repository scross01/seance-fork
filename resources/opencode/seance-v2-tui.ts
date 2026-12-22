// Séance TUI plugin for OpenCode V2
// Injected per launch through OPENCODE_CONFIG_CONTENT by resources/bin/opencode
// Reports the number of open session tabs to Séance.
import { Plugin } from "@opencode/plugin/tui";
import { createEffect, createRoot } from "solid-js";
import { execFile } from "node:child_process";

// Events that can only arrive after the server plugin has created the status
// row (via prompt-submit). Used once to resend a startup count that raced it.
const RESEND_ON = /^(session\.execution\.(succeeded|failed|interrupted)|permission\.asked)$/;

export default Plugin.define({
  id: "seance-tui",
  setup(ctx) {
    const env = { ...process.env };
    const binary = env.SEANCE_OPENCODE_BIN;
    if (!binary || !env.SEANCE_SOCKET_PATH || !env.SEANCE_SURFACE_ID ||
        !env.SEANCE_WORKSPACE_ID || env.SEANCE_OPENCODE_HOOKS_DISABLED === "1") return;

    const tabs = ctx.ui?.tabs;
    if (!tabs || typeof tabs.list !== "function") return;

    let last;
    let disposed = false;

    // Closing a tab keeps the session in storage and emits no server event.
    // Only the TUI knows which tabs are open, so read that list directly.
    function openCount() {
      return typeof tabs.enabled === "function" && !tabs.enabled() ? 1 : tabs.list().length;
    }

    function send(count) {
      if (disposed) return;
      const child = execFile(binary, ["ctl", "opencode-hook", "session-update"], {
        env, timeout: 750, killSignal: "SIGKILL", maxBuffer: 4096,
      }, () => {});
      child.stdin.on("error", () => {});
      child.stdin.end(JSON.stringify({
        workspace_id: env.SEANCE_WORKSPACE_ID,
        surface_id: env.SEANCE_SURFACE_ID,
        session_count: count,
      }));
    }

    function push(force) {
      const count = openCount();
      if (!force && count === last) return;
      last = count;
      send(count);
    }

    const dispose = createRoot((disposeRoot) => {
      createEffect(() => push(false));
      return disposeRoot;
    });

    let stopEvents;
    if (typeof ctx.data?.listen === "function") {
      stopEvents = ctx.data.listen(({ details }) => {
        if (!details?.type || !RESEND_ON.test(details.type)) return;
        const unsubscribe = stopEvents;
        stopEvents = undefined;
        if (typeof unsubscribe === "function") unsubscribe();
        push(true);
      });
    }

    return () => {
      disposed = true;
      if (typeof stopEvents === "function") stopEvents();
      stopEvents = undefined;
      dispose();
    };
  },
});
