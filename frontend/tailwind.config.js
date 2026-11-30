/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: { tinta: "#14213D", ambar: "#F4A300", papel: "#FBF8F1" },
      fontFamily: {
        sans: ["'Segoe UI'", "system-ui", "-apple-system", "Roboto", "sans-serif"],
        mono: ["ui-monospace", "'Cascadia Mono'", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
};
