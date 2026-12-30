/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        cream: "#F5F1E9",
        ink: "#26364A",
        clay: {
          DEFAULT: "#E58B70",
          dark: "#B4563A",
          soft: "#F7E4DC",
        },
        sage: {
          DEFAULT: "#2F6F5E",
          soft: "#E4EFEA",
        },
        sand: "#DDD6C7",
        ivory: "#FBF9F4",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "sans-serif"],
        serif: ["Newsreader", "Georgia", "Cambria", "serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
