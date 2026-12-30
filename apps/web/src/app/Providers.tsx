import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ToastProvider } from "@/components/Toast";
import { freeOldPhotos } from "@/lib/photoUrls";
import { SessionProvider, useSession } from "./session";

function Toasts({ children }: { children: ReactNode }) {
  const { role } = useSession();
  return <ToastProvider role={role ?? "teacher"}>{children}</ToastProvider>;
}

export function Providers({ children }: { children: ReactNode }) {
  const [qc] = useState(() => freeOldPhotos(new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, retry: 1, networkMode: "always", refetchOnReconnect: true }, mutations: { networkMode: "always" } } })));
  return (
    <QueryClientProvider client={qc}>
      <SessionProvider>
        <Toasts>{children}</Toasts>
        {/* 떠 있는 화면 모드 버튼은 폰에서 저장·고치기 버튼을 가려서(#569 태웅님 점검) 뺐다. 화면 모드는 선생님 전체, 학부모 내 정보에서 바꾼다 */}
      </SessionProvider>
    </QueryClientProvider>
  );
}
