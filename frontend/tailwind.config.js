/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        cream: "#F3EEE3",
        "cream-card": "#FAF7F1",
        "cream-border": "#E2DACB",
        ink: "#111111",
        "ink-muted": "#5A544B",
        burnt: "#D9541E",
        "burnt-hover": "#B84314",
      },
    },
  },
  plugins: [],
};
