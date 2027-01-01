/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['"IBM Plex Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        surface: {
          0: '#0A0A0B',
          1: '#111114',
          2: '#16161B',
        },
        hairline: '#27272A',
        ink: {
          primary: '#E5E7EB',
          muted: '#9CA3AF',
          dim: '#6B7280',
        },
      },
    },
  },
  plugins: [],
};
