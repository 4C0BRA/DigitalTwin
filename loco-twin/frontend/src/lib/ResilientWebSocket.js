/**
 * ResilientWebSocket — Supplement A §6.2 (verbatim, DOM calls replaced with callbacks)
 *
 * Implements exponential backoff reconnect:
 *   Base: 500ms → doubles each attempt → capped at 30s → ±30% jitter
 *   5 states: CONNECTING | CONNECTED | BACKING_OFF | ERROR | FAILED
 *
 * Heartbeat watchdog: server pings every 15s.
 * If no message for 10s → force reconnect (§6.2 startHeartbeat).
 */
export class ResilientWebSocket {
  constructor(url, { onMessage, onStateChange } = {}) {
    this.url = url;
    this.attempt = 0;
    this.maxAttempts = 20;         // ~5 minutes total before FAILED
    this.baseDelayMs = 500;        // First retry: 500ms
    this.maxDelayMs = 30000;       // Cap at 30 seconds
    this.jitterFactor = 0.3;       // ±30% jitter to avoid thundering herd
    this.ws = null;
    this.pingInterval = null;
    this.lastMessageAt = Date.now();

    // Callbacks (replaces DOM manipulation from §6.2)
    this.onMessage     = onMessage     || (() => {});
    this.onStateChange = onStateChange || (() => {});
  }

  connect() {
    this.updateUI('CONNECTING');
    try {
      this.ws = new WebSocket(this.url);
      this.ws.binaryType = 'arraybuffer';  // For MessagePack (future)

      this.ws.onopen = () => {
        this.attempt = 0;
        this.lastMessageAt = Date.now();   // Reset on connect so heartbeat doesn't fire immediately
        this.updateUI('CONNECTED');
        this.startHeartbeat();
      };

      this.ws.onmessage = (event) => {
        this.lastMessageAt = Date.now();
        try {
          const frame = typeof event.data === 'string'
            ? JSON.parse(event.data)
            : JSON.parse(new TextDecoder().decode(event.data));
          // Skip meta control messages (but still update lastMessageAt above)
          if (frame.type !== 'connected' && frame.type !== 'subscribed') {
            this.onMessage(frame);
          }
        } catch (e) {
          console.warn('[ResilientWebSocket] Parse error:', e);
        }
      };

      this.ws.onclose = (event) => {
        this.stopHeartbeat();
        if (event.code !== 1000) {  // 1000 = intentional close
          this.scheduleReconnect();
        } else {
          this.updateUI('DISCONNECTED');
        }
      };

      this.ws.onerror = () => {
        this.updateUI('ERROR');
        // onclose will fire next — let it handle reconnect
      };
    } catch (e) {
      console.error('[ResilientWebSocket] Connect error:', e);
      this.scheduleReconnect();
    }
  }

  scheduleReconnect() {
    if (this.attempt >= this.maxAttempts) {
      this.updateUI('FAILED');
      return;
    }
    const base = Math.min(this.baseDelayMs * Math.pow(2, this.attempt), this.maxDelayMs);
    const jitter = base * this.jitterFactor * (Math.random() * 2 - 1);
    const delay = Math.round(base + jitter);
    this.attempt++;
    this.updateUI('BACKING_OFF', delay);
    setTimeout(() => this.connect(), delay);
  }

  startHeartbeat() {
    this.lastMessageAt = Date.now();
    this.pingInterval = setInterval(() => {
      if (Date.now() - this.lastMessageAt > 10000) {
        console.warn('[ResilientWebSocket] Heartbeat timeout — force reconnect');
        this.ws?.close(4001, 'Heartbeat timeout');
      }
    }, 5000);
  }

  stopHeartbeat() {
    clearInterval(this.pingInterval);
    this.pingInterval = null;
  }

  /**
   * §6.2 updateUI(state) — replaces DOM manipulation with state callback.
   * Called by the Zustand store subscriber to update UI.
   */
  updateUI(state, retryDelayMs = null) {
    this.onStateChange(state, retryDelayMs);
  }

  /** Manual reconnect reset — triggered by "Reconnect" button (§6.3). */
  reconnect() {
    this.attempt = 0;
    this.ws?.close(1000, 'Manual reconnect');
    this.connect();
  }

  close() {
    this.stopHeartbeat();
    this.ws?.close(1000, 'Intentional close');
  }
}
