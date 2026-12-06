"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import SettingsPage from "@/app/settings/page";
import { XIcon } from "@/components/ui/icons";
import { useLocalizedDom } from "@/lib/use-localized-dom";

export function SettingsDialog({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const [language, setLanguage] = useState<"zh" | "en">("zh");
  useLocalizedDom(dialogRef, language);

  useEffect(() => {
    const read = () => {
      setLanguage(localStorage.getItem("opentalos.language") === "en" ? "en" : "zh");
    };
    read();
    window.addEventListener("opentalos-settings-changed", read);
    return () => window.removeEventListener("opentalos-settings-changed", read);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-3 sm:p-6"
      onClick={onClose}
      role="presentation"
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="设置"
        className="relative max-h-[92vh] w-[min(1200px,96vw)] overflow-y-auto rounded-xl border border-border bg-surface pt-10 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <button
          type="button"
          aria-label="关闭设置"
          onClick={onClose}
          className="absolute right-4 top-4 z-10 rounded-lg p-1.5 text-text-secondary hover:bg-sidebar hover:text-text"
        >
          <XIcon width={18} height={18} />
        </button>
        <SettingsPage />
      </div>
    </div>,
    document.body
  );
}
