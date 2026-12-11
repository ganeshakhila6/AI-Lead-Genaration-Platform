/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#14243d",
        muted: "#65758b",
        line: "#e2e8f0",
        canvas: "#f4f7fb",
        brand: {
          50: "#eef5ff",
          100: "#dceaff",
          500: "#3978e5",
          600: "#2866d2",
          700: "#2154b0",
        },
      },
      boxShadow: {
        panel: "0 1px 2px rgba(20, 34, 57, 0.04), 0 10px 26px -20px rgba(20, 34, 57, 0.22)",
      },
    },
  },
  plugins: [],
};
