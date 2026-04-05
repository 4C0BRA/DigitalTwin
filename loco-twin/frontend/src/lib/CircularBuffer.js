/**
 * CircularBuffer.js — Supplement A §2.2 verbatim
 * ================================================
 * Ring buffer holding last 15 minutes of telemetry at 1 Hz = 900 frames.
 *
 * const REPLAY_CAPACITY = 900;   // 15 min × 60 sec × 1 Hz
 * const replayBuffer = new CircularBuffer(REPLAY_CAPACITY);
 *
 * Items stored: { t: event_time_ms, data: frame }
 */
export class CircularBuffer {
  constructor(capacity) {
    this.capacity = capacity;
    this._buf = new Array(capacity);
    this._head = 0;   // Points to oldest item
    this._size = 0;
  }

  /** Push a new item. Overwrites oldest when full. */
  push(item) {
    const writeIdx = (this._head + this._size) % this.capacity;
    this._buf[writeIdx] = item;
    if (this._size < this.capacity) {
      this._size++;
    } else {
      // Buffer full — advance head (evicts oldest)
      this._head = (this._head + 1) % this.capacity;
    }
  }

  /** Access item by logical index (0 = oldest). */
  at(idx) {
    if (idx < 0 || idx >= this._size) return undefined;
    return this._buf[(this._head + idx) % this.capacity];
  }

  /** Number of items currently in the buffer. */
  get length() {
    return this._size;
  }

  /**
   * §2.2 — replayBuffer.indexAt(cursorMs)
   * Binary search for the item closest to the given timestamp.
   * Returns logical index (0 = oldest).
   */
  indexAt(cursorMs) {
    if (this._size === 0) return 0;
    let lo = 0, hi = this._size - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if ((this.at(mid)?.t ?? 0) < cursorMs) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  /** Timestamp of the oldest frame (start of timeline). */
  get startMs() {
    return this._size > 0 ? (this.at(0)?.t ?? 0) : 0;
  }

  /** Timestamp of the newest frame (end of timeline). */
  get endMs() {
    return this._size > 0 ? (this.at(this._size - 1)?.t ?? 0) : 0;
  }

  /** Duration of the buffer in milliseconds. */
  get spanMs() {
    return this.endMs - this.startMs;
  }

  /** Export all items as an array (oldest first). */
  toArray() {
    const result = [];
    for (let i = 0; i < this._size; i++) {
      result.push(this.at(i));
    }
    return result;
  }

  /** Clear the buffer. */
  clear() {
    this._head = 0;
    this._size = 0;
  }
}
