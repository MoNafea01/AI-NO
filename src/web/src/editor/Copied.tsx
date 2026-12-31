import { useRef, useState } from "react";

export function useCopy(value: string) {
  const [copied, setCopied] = useState("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(value);
    } catch {
      // The text is there to be selected and copied by hand.
    }
  };
  return { copied: copied === value, copy };
}

/** A value to copy, with a button for it. */
export function Copied({ label, value }: { label: string; value: string }) {
  const input = useRef<HTMLInputElement>(null);
  const { copied, copy } = useCopy(value);
  return (
    <label className="field">
      {label}
      <span className="copied">
        <input ref={input} readOnly value={value} onFocus={(e) => e.target.select()} />
        <button type="button" className="button" aria-label={`Copy ${label.toLowerCase()}`}
          onClick={() => {
            input.current!.select();
            void copy();
          }}
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </span>
    </label>
  );
}
