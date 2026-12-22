/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL: string;
  readonly VITE_DEMO_ACCOUNTS?: string;
  readonly VITE_QA_TOOLS?: string;
  readonly VITE_OPTIONAL_FEATURES?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
