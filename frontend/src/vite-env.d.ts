declare module '*.module.scss' {
  const classes: Readonly<Record<string, string>>;
  export default classes;
}

/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** server — в режиме разработки ходить в настоящий API вместо имитации (стенд, #76). */
  readonly VITE_CONSOLE_API?: 'server' | 'fixtures';
}
