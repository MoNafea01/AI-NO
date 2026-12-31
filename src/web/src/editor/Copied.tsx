import { useEffect, useRef, useState } from "react";
import { msg } from "../i18n";

export function useCopy(value: string) {
  const [copied, setCopied] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(""), 3000);
    return () => window.clearTimeout(timer);
  }, [copied]);
  const copy = async () => {
    setCopied("");
    setFailed(false);
    try {
      await navigator.clipboard.writeText(value);
      setCopied(value);
    } catch {
      setFailed(true);
    }
  };
  return { copied: copied === value && !!copied, failed, copy };
}

/** A value to copy, with a button for it. */
export function Copied({ label, value }: { label: string; value: string }) {
  const input = useRef<HTMLInputElement>(null);
  const { copied, failed, copy } = useCopy(value);
  return (
    <label className="field">
      {label}
      <span className="copied">
        <input ref={input} readOnly value={value} onFocus={(e) => e.target.select()} />
        <button type="button" className="button" aria-label={msg.endpoint.copy2(label.toLowerCase())}
          onClick={() => {
            input.current!.select();
            void copy();
          }}
        >
          {copied ? msg.endpoint.copied : msg.endpoint.copy}
        </button>
      </span>
      {value.startsWith("http") && <span className="address-full" dir="ltr">{value}</span>}
      {failed && <small role="alert">{msg.endpoint.copyFailedSelectThe}</small>}
    </label>
  );
}
