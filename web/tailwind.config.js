/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Google Sans Flex"', 'system-ui', 'sans-serif'],
        mono: ['"Google Sans Flex"', 'system-ui', 'sans-serif'],
      },
      colors: {
        canvas: '#F7F6F3',
        surface: '#FFFFFF',
        subtle: '#FBFBFA',
        hairline: '#EAEAEA',
        ink: {
          strong: '#111111',
          primary: '#2F3437',
          muted: '#787774',
          dim: '#9B9A97',
        },
        pastel: {
          greenBg: '#EDF3EC',
          greenText: '#346538',
          redBg: '#FDEBEC',
          redText: '#9F2F2D',
          blueBg: '#E1F3FE',
          blueText: '#1F6C9F',
          yellowBg: '#FBF3DB',
          yellowText: '#956400',
        },
      },
    },
  },
  plugins: [],
};
