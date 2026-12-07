/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** The API's https origin on the Vercel deployment (design §17.6); unset elsewhere. */
  readonly VITE_API_BASE?: string
  readonly VITE_PUBLIC_ACCESS?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
