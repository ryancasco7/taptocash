/* TapCash Interactive Tap-to-Earn Client Engine
 * All reward calculations happen authoritatively on the Flask backend.
 * Uses authenticated HMAC-SHA256 signed tap batches and idempotency keys.
 * Offline taps are NEVER credited or queued for real earnings.
 */
class TapCashGameEngine {
  constructor(initialState) {
    this.state = initialState;
    this.sessionId = null;
    this.sessionSecret = null;
    this.sequence = 0;
    this.pendingTaps = 0;
    this.flushTimer = null;
    this.flushing = false;
    this.offlineTaps = 0;

    this.coinEl = document.getElementById("tap-coin-btn");
    this.stageEl = document.getElementById("coin-stage");
    this.statusEl = document.getElementById("tap-status-badge");

    this.bindEvents();
    this.startSession();
    this.updateUI();
    window.addEventListener("online", () => this.onConnectivityChange());
    window.addEventListener("offline", () => this.onConnectivityChange());
  }

  async hmacSha256(secret, message) {
    const enc = new TextEncoder();
    const key = await crypto.subtle.importKey(
      "raw",
      enc.encode(secret),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"]
    );
    const sig = await crypto.subtle.sign("HMAC", key, enc.encode(message));
    return Array.from(new Uint8Array(sig))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  }

  async startSession() {
    if (!navigator.onLine) {
      this.setStatus("Offline — Taps are not credited while offline", "warning");
      return;
    }
    try {
      const resp = await fetch("/api/v1/game/session", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": TapCash.getCsrfToken()
        }
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        this.setStatus(data.error || "Unable to start session", "danger");
        return;
      }
      this.sessionId = data.session_id;
      this.sessionSecret = data.session_secret;
      this.sequence = data.last_sequence || 0;
      this.state = data.state;
      this.setStatus("Connected • Server-verified session active", "success");
      this.updateUI();
    } catch {
      this.setStatus("Connection error — retrying on next tap", "warning");
    }
  }

  onConnectivityChange() {
    if (navigator.onLine) {
      this.offlineTaps = 0;
      this.startSession();
    } else {
      this.setStatus("Offline — Uncredited preview only", "warning");
    }
  }

  bindEvents() {
    if (!this.coinEl) return;
    this.coinEl.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      this.handleTap(e);
    });
    // Also support keyboard Enter/Space for accessibility
    this.coinEl.addEventListener("keydown", (e) => {
      if (e.key === " " || e.key === "Enter") {
        e.preventDefault();
        this.handleTap();
      }
    });
  }

  handleTap(event) {
    // Visual feedback
    this.coinEl.classList.add("coin-pressed");
    setTimeout(() => this.coinEl.classList.remove("coin-pressed"), 85);

    const rect = this.stageEl.getBoundingClientRect();
    const x = event ? event.clientX - rect.left : rect.width / 2;
    const y = event ? event.clientY - rect.top : rect.height / 2 - 20;

    if (!navigator.onLine) {
      this.offlineTaps += 1;
      this.spawnFloat(x, y, "OFFLINE");
      this.setStatus(`Offline (${this.offlineTaps} uncredited tap${this.offlineTaps === 1 ? "" : "s"})`, "warning");
      return;
    }

    if (this.state.remaining_daily_allowance - this.pendingTaps <= 0) {
      this.spawnFloat(x, y, "DAILY CAP");
      this.setStatus("Daily tap allowance reached — resets 12:00 AM PHT", "info");
      return;
    }

    this.pendingTaps += 1;
    const rewardLabel = "+" + TapCash.formatPhpExact(this.state.reward_per_tap_units || 1);
    this.spawnFloat(x, y, rewardLabel);
    this.updatePendingHint();

    if (this.pendingTaps >= 15) {
      this.flushBatch();
    } else {
      clearTimeout(this.flushTimer);
      this.flushTimer = setTimeout(() => this.flushBatch(), 650);
    }
  }

  spawnFloat(x, y, text) {
    if (!this.stageEl) return;
    const el = document.createElement("span");
    el.className = "floating-plus";
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
    el.textContent = text;
    this.stageEl.appendChild(el);
    setTimeout(() => el.remove(), 860);
  }

  async flushBatch() {
    if (this.flushing || this.pendingTaps <= 0) return;
    if (!this.sessionId || !this.sessionSecret) {
      await this.startSession();
      if (!this.sessionId) return;
    }

    const batchCount = Math.min(this.pendingTaps, 50);
    this.pendingTaps -= batchCount;
    this.flushing = true;
    this.sequence += 1;
    const seq = this.sequence;
    const idemKey = `${this.sessionId}-${seq}-${crypto.randomUUID()}`;
    const msg = `${this.sessionId}:${seq}:${batchCount}:${idemKey}`;

    try {
      const signature = await this.hmacSha256(this.sessionSecret, msg);
      const resp = await fetch("/api/v1/game/tap", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": TapCash.getCsrfToken()
        },
        body: JSON.stringify({
          session_id: this.sessionId,
          sequence_number: seq,
          tap_count: batchCount,
          idempotency_key: idemKey,
          signature
        })
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        if ((data.error || "").toLowerCase().includes("session")) {
          await this.startSession();
        }
        this.setStatus(data.error || "Batch rejected", "danger");
      } else {
        this.state = data.state;
        this.updateUI();
        if (data.message) {
          TapCash.toast(data.message, "warning");
        }
        if (data.newly_unlocked_achievements && data.newly_unlocked_achievements.length > 0) {
          data.newly_unlocked_achievements.forEach((title) => {
            TapCash.toast(`Achievement Unlocked: ${title}!`, "success");
          });
        }
        if (data.accepted_taps > 0) {
          this.setStatus(`Verified +${data.accepted_taps} taps (${data.earned_php})`, "success");
        } else if (data.rejection_reason === "daily_limit_reached") {
          this.setStatus("Daily tap allowance reached — resets 12:00 AM PHT", "info");
        }
      }
    } catch {
      this.setStatus("Network error while verifying taps", "warning");
    } finally {
      this.flushing = false;
      this.updatePendingHint();
      if (this.pendingTaps > 0) {
        setTimeout(() => this.flushBatch(), 300);
      }
    }
  }

  updatePendingHint() {
    const el = document.getElementById("pending-sync-label");
    if (!el) return;
    if (this.pendingTaps > 0) {
      el.textContent = `Verifying ${this.pendingTaps} tap${this.pendingTaps === 1 ? "" : "s"}...`;
      el.classList.remove("hidden");
    } else {
      el.classList.add("hidden");
    }
  }

  setStatus(text, tone = "success") {
    if (!this.statusEl) return;
    const classes = {
      success: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
      warning: "bg-amber-500/15 text-amber-300 border-amber-500/30",
      danger: "bg-rose-500/15 text-rose-300 border-rose-500/30",
      info: "bg-blue-500/15 text-blue-300 border-blue-500/30"
    };
    this.statusEl.className = `inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-medium border ${classes[tone] || classes.info}`;
    this.statusEl.textContent = text;
  }

  setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  updateUI() {
    const s = this.state;
    this.setText("stat-wallet-balance", TapCash.formatPhpExact(s.wallet_available_units));
    this.setText("stat-lifetime-taps", Number(s.lifetime_taps || 0).toLocaleString());
    this.setText("stat-today-taps", Number(s.today_valid_taps || 0).toLocaleString());
    this.setText("stat-remaining-taps", Number(s.remaining_daily_allowance || 0).toLocaleString());
    this.setText("stat-today-earnings", TapCash.formatPhpExact(s.today_earnings_units));
    this.setText("stat-daily-limit", Number(s.daily_tap_limit || 10000).toLocaleString());
    this.setText("stat-progress-pct", `${Number(s.daily_progress_pct || 0).toFixed(1)}%`);
    this.setText("stat-level", `Level ${s.level || 1}`);
    this.setText("stat-xp", `${Number(s.xp || 0).toLocaleString()} XP`);
    this.setText("stat-bot-today", Number(s.today_bot_taps || 0).toLocaleString());

    const bar = document.getElementById("daily-progress-bar");
    if (bar) bar.style.width = `${Math.min(100, Number(s.daily_progress_pct || 0))}%`;
  }
}

window.TapCashGameEngine = TapCashGameEngine;
