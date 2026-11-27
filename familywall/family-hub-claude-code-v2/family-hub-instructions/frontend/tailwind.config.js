/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      screens: { xs: '360px' },
      // Page background; must equal PAGE_BACKGROUND in src/theme/colors.ts (asserted by a unit test).
      colors: { canvas: '#F0EDE6' },
      boxShadow: {
        card: '0 1px 2px rgba(60, 50, 30, 0.10), 0 2px 6px rgba(60, 50, 30, 0.08)',
        'card-hover': '0 2px 4px rgba(60, 50, 30, 0.12), 0 6px 14px rgba(60, 50, 30, 0.12)',
      },
      fontFamily: {
        sans: ['system-ui', '-apple-system', '"Segoe UI"', '"Noto Sans TC"', '"PingFang TC"', '"Microsoft JhengHei"', 'sans-serif'],
      },
      keyframes: {
        'fade-in': { from: { opacity: '0' }, to: { opacity: '1' } },
        'pop-in': { from: { opacity: '0', transform: 'translate(-50%, -48%) scale(0.97)' }, to: { opacity: '1', transform: 'translate(-50%, -50%) scale(1)' } },
      },
      animation: { 'fade-in': 'fade-in 120ms ease-out', 'pop-in': 'pop-in 140ms ease-out' },
    },
  },
  plugins: [],
}
