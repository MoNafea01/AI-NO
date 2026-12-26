import { createContext, type ReactNode, use } from "react";
import { type Api, api, serverApi } from "./api";
import { useAccount } from "./App";

const ApiContext = createContext<Api>(api);

/** What is inside is about an inference flow that is only on the server, though the page is of this computer. */
export const OnServer = ({ children }: { children: ReactNode }) => <ApiContext value={serverApi}>{children}</ApiContext>;

/** The calls for what the page shows, wherever that is. */
export const useApi = () => use(ApiContext);

/** Where the page of an inference flow is, and whether the flow is on this computer. */
export function useFlowPlace() {
  const there = useApi() === serverApi;
  const { isLocal } = useAccount();
  return { path: there ? SERVER_FLOWS : "/inference", isHere: isLocal && !there };
}
export const SERVER_FLOWS = "/server/inference";
