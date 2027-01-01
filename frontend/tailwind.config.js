import v3Palette from './tailwind.v3-palette.js'

/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        ...v3Palette,
        gray: {
          ...v3Palette.gray,
          850: '#1a1f2e',
          900: '#0f1117',
          950: '#080b11',
        },
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
      },
    },
  },
  plugins: [],
}
