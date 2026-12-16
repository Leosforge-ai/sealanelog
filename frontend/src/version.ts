declare const __APP_VERSION__: string

/** The release shown in the page footer; taken from package.json at build time. */
export const APP_VERSION = typeof __APP_VERSION__ === 'string' ? __APP_VERSION__ : 'dev'
export const RELEASES_URL = 'https://github.com/Leosforge-ai/sealanelog/releases'
