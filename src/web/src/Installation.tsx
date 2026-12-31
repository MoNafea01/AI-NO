import { msg } from "./i18n";
import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, type Installation, type Torch } from "./api";
import { useAccount } from "./App";
import { errorText } from "./ui";

const VERSIONS: { id: "cpu" | "gpu"; label: string; size: string }[] = [
  { id: "cpu", label: "CPU", get size() { return msg.installation.about145Mb; } },
  { id: "gpu", get label() { return msg.installation.nvidiaGpu; }, get size() { return msg.installation.about23Gb; } },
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
      ? msg.installation.gettingPytorchReady
      : percent < 100
        ? msg.installation.downloadingPytorch(percent)
        : msg.installation.finishingPytorchInstallation;
  return (
    <div className="torch-progress">
      <span role="status">{text}</span>
      <progress max={100} value={percent === null || percent === 100 ? undefined : percent} aria-label={msg.installation.pytorch} />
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
      <legend>{msg.installation.pytorchForNeuralNetworks}</legend>
      {torch.installing ? (
        <div className="torch-row">
          <Progress torch={torch} />
          <button className="button" onClick={() => void change(api.cancelTorch)}>
            {msg.installation.cancel}
          </button>
        </div>
      ) : (
        <div className="torch-row">
          {VERSIONS.map(({ id, label, size }) =>
            torch.version === id ? (
              <button key={id} className="button" onClick={() => void change(() => api.setTorch(null))}>
                {msg.installation.removeTheVersion(label)}
              </button>
            ) : (
              <button key={id} className="button" onClick={() => void change(() => api.setTorch(id))}>
                {torch.version ? msg.installation.changeTo : msg.installation.install} {label} <small>{size}</small>
              </button>
            ),
          )}
        </div>
      )}
      <p className="hint">
        {torch.version
          ? msg.installation.theVersionIsInstalled(torch.version === "gpu" ? msg.installation.nvidiaGpu : "CPU")
          : msg.installation.notInstalledEverythingExcept}{" "}
        {!torch.installing && msg.installation.theGpuVersionNeeds}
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
          <span>{msg.installation.neuralNetworksNeedPytorch}</span>
          <button className="button" onClick={onSettings}>
            {msg.installation.installPytorch}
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
          {msg.installation.runningWorkflowsWillStop}
          <button className="button danger" onClick={() => void quit()}>
            {msg.installation.closeAiNo}
          </button>
          <button className="button quiet" onClick={() => setAsking(false)}>
            {msg.installation.cancel}
          </button>
        </>
      ) : (
        <button className="button quiet" onClick={() => setAsking(true)}>
          {msg.installation.closeAiNo2}
        </button>
      )}
    </span>
  );
}
