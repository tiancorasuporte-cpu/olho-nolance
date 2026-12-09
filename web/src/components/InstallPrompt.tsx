import { useEffect, useState } from "react";

const DISMISS_KEY = "onl_pwa_install_dismissed";
const DISMISS_DAYS = 7;
/** How long to wait for Chromium's beforeinstallprompt before showing manual steps. */
const SHOW_DELAY_MS = 3500;

type BeforeInstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};

type Mode = "native" | "ios" | "android-manual" | "in-app";

function isStandalone(): boolean {
  if (typeof window === "undefined") return true;
  const mq =
    window.matchMedia("(display-mode: standalone)").matches ||
    window.matchMedia("(display-mode: fullscreen)").matches ||
    window.matchMedia("(display-mode: minimal-ui)").matches;
  const ios = Boolean((navigator as Navigator & { standalone?: boolean }).standalone);
  return mq || ios;
}

function isIos(): boolean {
  const ua = navigator.userAgent;
  return /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}

function isAndroid(): boolean {
  return /Android/i.test(navigator.userAgent);
}

/** Phones and tablets only: the invite is not shown on desktop. */
function isMobileDevice(): boolean {
  if (typeof navigator === "undefined") return false;
  return isIos() || isAndroid() || /Mobi|Tablet/i.test(navigator.userAgent);
}

/** Browsers embedded in other apps (Instagram, Facebook, TikTok, Android WebView…) cannot install. */
function isInAppBrowser(): boolean {
  const ua = navigator.userAgent;
  return /FBAN|FBAV|FB_IAB|Instagram|Line\/|TikTok|musical_ly|Snapchat|; wv\)/i.test(ua);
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
 * Invites phone users to install the portal (PWA) on the home screen.
 * Android/Chromium: native install dialog via beforeinstallprompt, or manual steps when the
 * browser does not offer it. iPhone/iPad: "Compartilhar > Adicionar à Tela de Início".
 * Hidden on desktop, when already installed (standalone) and for a few days after "Agora não".
 */
export function InstallPrompt() {
  const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null);
  const [mode, setMode] = useState<Mode | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!isMobileDevice() || isStandalone() || wasDismissedRecently()) return;

    const onBip = (e: Event) => {
      e.preventDefault();
      setDeferred(e as BeforeInstallPromptEvent);
      setMode("native");
    };
    const onInstalled = () => {
      setMode(null);
      setDeferred(null);
    };
    window.addEventListener("beforeinstallprompt", onBip);
    window.addEventListener("appinstalled", onInstalled);

    const timer = window.setTimeout(() => {
      if (isStandalone() || wasDismissedRecently()) return;
      setMode((current) => {
        if (current) return current; // native prompt already captured
        if (isInAppBrowser()) return "in-app";
        if (isIos()) return "ios";
        return "android-manual";
      });
    }, SHOW_DELAY_MS);

    return () => {
      window.removeEventListener("beforeinstallprompt", onBip);
      window.removeEventListener("appinstalled", onInstalled);
      window.clearTimeout(timer);
    };
  }, []);

  if (!mode || isStandalone()) return null;

  async function install() {
    if (!deferred) return;
    setBusy(true);
    try {
      await deferred.prompt();
      const choice = await deferred.userChoice;
      if (choice.outcome !== "accepted") dismiss();
    } catch {
      dismiss();
    } finally {
      setBusy(false);
      setDeferred(null);
      setMode(null);
    }
  }

  function close() {
    dismiss();
    setMode(null);
  }

  let text: React.ReactNode;
  if (mode === "native") {
    text = <>Instale o app na tela inicial para abrir mais rápido, em tela cheia.</>;
  } else if (mode === "ios") {
    text = (
      <>
        Toque em <b>Compartilhar</b> <ShareIcon /> e depois em <b>Adicionar à Tela de Início</b>.
      </>
    );
  } else if (mode === "in-app") {
    text = (
      <>
        Abra esta página no <b>{isIos() ? "Safari" : "Chrome"}</b> para instalar o app na tela inicial.
      </>
    );
  } else {
    text = (
      <>
        No menu do navegador <b>⋮</b>, toque em <b>Instalar app</b> ou <b>Adicionar à tela inicial</b>.
      </>
    );
  }

  return (
    <div className="install-prompt" role="dialog" aria-label="Instalar aplicativo">
      <div className="install-prompt-icon" aria-hidden>
        <img src="/pwa-192.png" alt="" width={48} height={48} />
      </div>
      <div className="install-prompt-body">
        <strong>Instale o app ONL Sports</strong>
        <p>{text}</p>
      </div>
      <div className="install-prompt-actions">
        {mode === "native" && (
          <button type="button" className="install-prompt-yes" disabled={busy} onClick={() => void install()}>
            {busy ? "…" : "Instalar"}
          </button>
        )}
        <button type="button" className="install-prompt-no" onClick={close}>
          {mode === "native" ? "Agora não" : "Entendi"}
        </button>
      </div>
    </div>
  );
}

/** iOS share glyph (square with an up arrow), inline with the text. */
function ShareIcon() {
  return (
    <svg
      className="install-prompt-share"
      viewBox="0 0 24 24"
      width="14"
      height="14"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M12 3v12" />
      <path d="M8 7l4-4 4 4" />
      <path d="M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1" />
    </svg>
  );
}
