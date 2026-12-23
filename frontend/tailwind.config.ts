import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["selector", '[data-theme="dark"]'],
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-geist-sans)", "var(--font-khmer)", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["var(--font-geist-mono)", "ui-monospace", "monospace"],
        khmer: ["var(--font-khmer)", "Kantumruy Pro", "sans-serif"],
      },
      colors: {
        background: "oklch(var(--background-ch) / <alpha-value>)",
        foreground: "oklch(var(--foreground-ch) / <alpha-value>)",
        card: {
          DEFAULT: "oklch(var(--card-ch) / <alpha-value>)",
          foreground: "oklch(var(--card-foreground-ch) / <alpha-value>)",
        },
        popover: {
          DEFAULT: "oklch(var(--popover-ch) / <alpha-value>)",
          foreground: "oklch(var(--popover-foreground-ch) / <alpha-value>)",
        },
        primary: {
          DEFAULT: "oklch(var(--primary-ch) / <alpha-value>)",
          foreground: "oklch(var(--primary-foreground-ch) / <alpha-value>)",
        },
        secondary: {
          DEFAULT: "oklch(var(--secondary-ch) / <alpha-value>)",
          foreground: "oklch(var(--secondary-foreground-ch) / <alpha-value>)",
        },
        muted: {
          DEFAULT: "oklch(var(--muted-ch) / <alpha-value>)",
          foreground: "oklch(var(--muted-foreground-ch) / <alpha-value>)",
        },
        accent: {
          DEFAULT: "oklch(var(--accent-ch) / <alpha-value>)",
          foreground: "oklch(var(--accent-foreground-ch) / <alpha-value>)",
        },
        gold: {
          DEFAULT: "oklch(var(--gold-ch) / <alpha-value>)",
          foreground: "oklch(var(--gold-foreground-ch) / <alpha-value>)",
        },
        destructive: "oklch(var(--destructive-ch) / <alpha-value>)",
        border: "oklch(var(--border-ch) / <alpha-value>)",
        input: "oklch(var(--input-ch) / <alpha-value>)",
        ring: "oklch(var(--ring-ch) / <alpha-value>)",
        success: {
          DEFAULT: "oklch(var(--success-ch) / <alpha-value>)",
          soft: "oklch(var(--success-soft-ch) / <alpha-value>)",
        },
        warning: {
          DEFAULT: "oklch(var(--warning-ch) / <alpha-value>)",
          soft: "oklch(var(--warning-soft-ch) / <alpha-value>)",
        },
        info: {
          DEFAULT: "oklch(var(--info-ch) / <alpha-value>)",
          soft: "oklch(var(--info-soft-ch) / <alpha-value>)",
        },
        danger: {
          DEFAULT: "oklch(var(--danger-ch) / <alpha-value>)",
          soft: "oklch(var(--danger-soft-ch) / <alpha-value>)",
        },
        sidebar: {
          DEFAULT: "oklch(var(--sidebar-ch) / <alpha-value>)",
          foreground: "oklch(var(--sidebar-foreground-ch) / <alpha-value>)",
          primary: "oklch(var(--sidebar-primary-ch) / <alpha-value>)",
          "primary-foreground": "oklch(var(--sidebar-primary-foreground-ch) / <alpha-value>)",
          accent: "oklch(var(--sidebar-accent-ch) / <alpha-value>)",
          "accent-foreground": "oklch(var(--sidebar-accent-foreground-ch) / <alpha-value>)",
          border: "oklch(var(--sidebar-border-ch) / <alpha-value>)",
        },
      },
    },
  },
  plugins: [],
};

export default config;
