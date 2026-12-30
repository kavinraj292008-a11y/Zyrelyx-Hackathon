/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        parchment: "#E9E0C7",
        paper: "#F3ECDA",
        ink: {
          DEFAULT: "#292D27",
          muted: "#5A5F55",
        },
        brass: "#C1A33A",
        moss: "#3A543B",
        rust: "#9E472A",
        hairline: "rgba(41, 45, 39, 0.18)",
      },
      fontFamily: {
        serif: ["Newsreader", "Georgia", "Cambria", "serif"],
        sans: ["Plus Jakarta Sans", "system-ui", "-apple-system", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
