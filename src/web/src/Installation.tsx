import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, type Installation, type Torch } from "./api";
import { useAccount } from "./App";
import { errorText } from "./ui";

const VERSIONS: { id: "cpu" | "gpu"; label: string; size: string }[] = [
  { id: "cpu", label: "CPU", size: "about 145 MB" },
  { id: "gpu", label: "NVIDIA GPU", size: "about 2.3 GB" },
];

/** What an installed copy knows about itself; nothing on a server. */
export function useInstallation() {
  const { isLocal } = useAccount();
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["installation"],
    queryFn: api.installation,
    enabled: isLocal,
    refetchInterval: (q) => {
      const { torch, update } = q.state.data ?? {};
      return torch?.installing || update?.checking || update?.percent != null || update?.ready ? 1000 : false;
    },
  });
  const { data } = query;
  // Another PyTorch may find a GPU that the last one could not use.
  const version = data?.torch.version;
  const before = useRef(version);
  useEffect(() => {
    if (before.current !== undefined && before.current !== version) {
      void queryClient.invalidateQueries({ queryKey: ["compute"] });
    }
    before.current = version;
  }, [version, queryClient]);
  return data;
}

export function useInstallationStatus() {
  const { isLocal } = useAccount();
  return useQuery({ queryKey: ["installation"], queryFn: api.installation, enabled: isLocal });
}

function Progress({ torch }: { torch: Torch }) {
  const { percent } = torch;
  const text =
    percent === null
      ? "Getting PyTorch ready…"
      : percent < 100
        ? `Downloading PyTorch: ${percent}%`
        : "Finishing PyTorch installation…";
  return (
    <div className="torch-progress">
      <span role="status">{text}</span>
      <progress max={100} value={percent === null || percent === 100 ? undefined : percent} aria-label="PyTorch" />
    </div>
  );
}

/** Which PyTorch an installed copy has. Any other copy uses the one of its own Python. */
export function TorchSetting() {
  const queryClient = useQueryClient();
  const torch = useInstallation()?.torch;
  const [error, setError] = useState("");
  if (!torch?.changeable) return null;

  async function change(run: () => Promise<Installation>) {
    setError("");
    try {
      queryClient.setQueryData(["installation"], await run());
    } catch (e) {
      setError(errorText(e));
    }
  }

  const problem = error || (!torch.installing && torch.error);
  return (
    <fieldset>
      <legend>PyTorch, for neural networks</legend>
      {torch.installing ? (
        <div className="torch-row">
          <Progress torch={torch} />
          <button className="button" onClick={() => void change(api.cancelTorch)}>
            Cancel
          </button>
        </div>
      ) : (
        <div className="torch-row">
          {VERSIONS.map(({ id, label, size }) =>
            torch.version === id ? (
              <button key={id} className="button" onClick={() => void change(() => api.setTorch(null))}>
                Remove the {label} version
              </button>
            ) : (
              <button key={id} className="button" onClick={() => void change(() => api.setTorch(id))}>
                {torch.version ? "Change to" : "Install"} {label} <small>{size}</small>
              </button>
            ),
          )}
        </div>
      )}
      <p className="hint">
        {torch.version
          ? `The ${torch.version === "gpu" ? "NVIDIA GPU" : "CPU"} version is installed.`
          : "Not installed. Everything except neural networks works without it."}{" "}
        {!torch.installing && "The GPU version needs an NVIDIA graphics card, and works on the CPU too."}
      </p>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
    </fieldset>
  );
}

/** Says in the editor that the networks in it can't run yet. */
export function TorchNotice({ onSettings }: { onSettings: () => void }) {
  const torch = useInstallation()?.torch;
  if (!torch?.changeable || torch.version) return null;
  return (
    <div className="torch-notice">
      {torch.installing ? (
        <Progress torch={torch} />
      ) : (
        <>
          <span>Neural networks need PyTorch, which is not installed.</span>
          <button className="button" onClick={onSettings}>
            Install PyTorch…
          </button>
        </>
      )}
    </div>
  );
}

/** Says that AI-NO is gone where the page stays. Its own window closes, and shows that itself. */
export function sayClosed(queryClient: QueryClient, why: true | "updating") {
  if (!("pywebview" in window)) queryClient.setQueryData(["closed"], why);
}

/** An installed copy has no window of its own to close. */
export function QuitButton() {
  const queryClient = useQueryClient();
  const installation = useInstallation();
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  if (!installation?.can_quit) return null;

  async function quit() {
    try {
      await api.quit();
      sayClosed(queryClient, true);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <span className="quit" role={asking ? "alert" : undefined}>
      {error ? (
        <span className="error">{error}</span>
      ) : asking ? (
        <>
          Running workflows will stop.
          <button className="button danger" onClick={() => void quit()}>
            Close AI-NO
          </button>
          <button className="button quiet" onClick={() => setAsking(false)}>
            Cancel
          </button>
        </>
      ) : (
        <button className="button quiet" onClick={() => setAsking(true)}>
          Close AI-NO…
        </button>
      )}
    </span>
  );
}
