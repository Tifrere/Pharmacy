import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Jetons de la maquette futuriste NEURYNEX (fond sombre, lueurs cyan)
        nx: {
          bg: "#04070d",
          panel: "#0a111c",
          panel2: "#0f1928",
          line: "#1b2a3d",
          ink: "#e8f4ff",
          mute: "#8aa0b8",
          cyan: "#22e4ff",
          hot: "#ff3d71",
          amber: "#ffb547",
          ok: "#3dffa8",
        },
      },
      boxShadow: {
        glow: "0 0 0 1px #22e4ff33, 0 0 24px -6px #22e4ff66",
        hot: "0 0 0 1px #ff3d7155, 0 0 24px -8px #ff3d71aa",
      },
      keyframes: {
        pulseDot: { "0%,100%": { opacity: "1" }, "50%": { opacity: ".35" } },
        scan: { "0%": { transform: "translateX(-100%)" }, "100%": { transform: "translateX(100%)" } },
      },
      animation: {
        pulseDot: "pulseDot 1.6s ease-in-out infinite",
        scan: "scan 2.4s linear infinite",
      },
    },
  },
  plugins: [],
};
export default config;
