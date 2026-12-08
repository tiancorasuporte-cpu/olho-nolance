import { useEffect, useState } from "react";

const DISMISS_KEY = "onl_pwa_install_dismissed";
const DISMISS_DAYS = 14;

type BeforeInstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};

function isStandalone(): boolean {
  if (typeof window === "undefined") return true;
  const mq = window.matchMedia("(display-mode: standalone)").matches;
  const ios = "standalone" in navigator && Boolean((navigator as Navigator & { standalone?: boolean }).standalone);
  return mq || ios;
}

function isIosSafari(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = navigator.userAgent;
  const iOS = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const webkit = /WebKit/.test(ua);
  const chromeIos = /CriOS|FxiOS|EdgiOS/.test(ua);
  return iOS && webkit && !chromeIos;
}

function wasDismissedRecently(): boolean {
  try {
    const raw = localStorage.getItem(DISMISS_KEY);
    if (!raw) return false;
    const at = Number(raw);
    if (!Number.isFinite(at)) return false;
    return Date.now() - at < DISMISS_DAYS * 24 * 60 * 60 * 1000;
  } catch {
    return false;
  }
}

function dismiss() {
  try {
    localStorage.setItem(DISMISS_KEY, String(Date.now()));
  } catch {
    /* ignore */
  }
}

/**
 * Asks to install the PWA when browsing in a normal browser tab.
 * Chrome/Edge/Android: native install prompt. iPhone Safari: short how-to.
 */
export function InstallPrompt() {
  const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null);
  const [visible, setVisible] = useState(false);
  const [iosHelp, setIosHelp] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (isStandalone() || wasDismissedRecently()) return;

    const onBip = (e: Event) => {
      e.preventDefault();
      setDeferred(e as BeforeInstallPromptEvent);
    };
    window.addEventListener("beforeinstallprompt", onBip);

    const timer = window.setTimeout(() => {
      if (isStandalone() || wasDismissedRecently()) return;
      if (isIosSafari()) {
        setIosHelp(true);
        setVisible(true);
      } else {
        // Chromium may fire BIP a bit late; show when we have it, or after wait if already captured
        setVisible(true);
      }
    }, 2500);

    return () => {
      window.removeEventListener("beforeinstallprompt", onBip);
      window.clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    if (deferred && !isStandalone() && !wasDismissedRecently()) {
      setVisible(true);
    }
  }, [deferred]);

  if (!visible || isStandalone()) return null;
  // On desktop Chromium without BIP yet, avoid empty "Instalar" that does nothing
  if (!iosHelp && !deferred) return null;

  async function install() {
    if (!deferred) return;
    setBusy(true);
    try {
      await deferred.prompt();
      const choice = await deferred.userChoice;
      if (choice.outcome === "accepted") {
        setVisible(false);
      } else {
        dismiss();
        setVisible(false);
      }
    } catch {
      dismiss();
      setVisible(false);
    } finally {
      setBusy(false);
      setDeferred(null);
    }
  }

  function close() {
    dismiss();
    setVisible(false);
  }

  return (
    <div className="install-prompt" role="dialog" aria-label="Instalar aplicativo">
      <div className="install-prompt-icon" aria-hidden>
        <img src="/pwa-192.png" alt="" width={48} height={48} />
      </div>
      <div className="install-prompt-body">
        <strong>Instalar ONL Sports?</strong>
        {iosHelp ? (
          <p>
            No iPhone: toque em <b>Compartilhar</b> e depois em <b>Adicionar à Tela de Início</b>.
          </p>
        ) : (
          <p>Instale o app na tela inicial para abrir mais rápido, em tela cheia.</p>
        )}
      </div>
      <div className="install-prompt-actions">
        {!iosHelp && (
          <button type="button" className="install-prompt-yes" disabled={busy} onClick={() => void install()}>
            {busy ? "…" : "Instalar"}
          </button>
        )}
        <button type="button" className="install-prompt-no" onClick={close}>
          Agora não
        </button>
      </div>
    </div>
  );
}
