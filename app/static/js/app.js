/* TapCash Global Frontend Helpers & PWA Registration */
window.TapCash = {
  getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  },

  formatPhpExact(units) {
    const val = (Number(units || 0) / 10000).toFixed(4);
    return "₱" + Number(val).toLocaleString("en-PH", {
      minimumFractionDigits: 4,
      maximumFractionDigits: 4
    });
  },

  formatPhp(units) {
    const val = (Number(units || 0) / 10000);
    return "₱" + val.toLocaleString("en-PH", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  },

  toast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const colors = {
      success: "border-emerald-500/40 bg-emerald-950/90 text-emerald-100",
      danger: "border-rose-500/40 bg-rose-950/90 text-rose-100",
      warning: "border-amber-500/40 bg-amber-950/90 text-amber-100",
      info: "border-violet-500/40 bg-slate-900/95 text-slate-100"
    };
    const el = document.createElement("div");
    el.className = `px-4 py-3 rounded-xl border shadow-xl text-sm font-medium transition-all duration-300 ${colors[type] || colors.info}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 300);
    }, 3500);
  },

  copyText(text, label = "Copied to clipboard!") {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(() => this.toast(label, "success"));
    } else {
      const inp = document.createElement("textarea");
      inp.value = text;
      document.body.appendChild(inp);
      inp.select();
      document.execCommand("copy");
      inp.remove();
      this.toast(label, "success");
    }
  }
};

// Register Service Worker for PWA installability
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}

// Install prompt handling
let deferredInstallPrompt = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
  document.querySelectorAll("[data-pwa-install]").forEach((btn) => {
    btn.classList.remove("hidden");
    btn.addEventListener("click", async () => {
      if (!deferredInstallPrompt) return;
      deferredInstallPrompt.prompt();
      await deferredInstallPrompt.userChoice;
      deferredInstallPrompt = null;
      btn.classList.add("hidden");
    });
  });
});
