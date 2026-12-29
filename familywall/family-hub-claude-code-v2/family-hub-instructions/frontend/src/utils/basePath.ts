/** URL prefix the app is served under: '' at the domain root, '/familywall' under a sub-path
 *  (set at build time by APP_BASE_PATH, see vite.config.ts). Never ends with a slash. */
export const BASE_PATH = import.meta.env.BASE_URL.replace(/\/+$/, '')
