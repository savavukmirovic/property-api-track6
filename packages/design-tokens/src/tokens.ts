/**
 * The one token set for the web app and, later, Expo. Values come from the design
 * canvas (apps/web/docs/DESIGN_SYSTEM.md §2.1). Web consumes the generated
 * `dist/tokens.css`; React Native consumes this object directly.
 */
export const tokens = {
  color: {
    text: {
      primary: "#14161F",
      secondary: "#464B5C",
      inverse: "#FFFFFF",
    },
    surface: {
      page: "#F6F7FA",
      card: "#FFFFFF",
      skeleton: "#EEF0F4",
      skeletonLine: "#DCDFE7",
      skeletonLine2: "#E5E7ED",
    },
    border: {
      default: "#E3E5EC",
      strong: "#C4C8D4",
    },
    brand: {
      solid: "#4B3BC4",
      hover: "#2F2396",
      soft: "#EFEDFC",
      border: "#C9C3F5",
      text: "#3A2CA8",
      ink: "#2A2160",
      focus: "#8A7DF0",
    },
    state: {
      loaded: {
        solid: "#0A7A55",
        text: "#0A6B4B",
        textStrong: "#0A5A3F",
        soft: "#E6F5EF",
        border: "#A9DCC6",
        panelBg: "#FFFFFF",
        panelBorder: "#E3E5EC",
      },
      empty: {
        solid: "#4B3BC4",
        text: "#3A2CA8",
        textStrong: "#2F2396",
        soft: "#EFEDFC",
        border: "#C9C3F5",
        panelBg: "#FFFFFF",
        panelBorder: "#E3E5EC",
      },
      stale: {
        solid: "#B87A1E",
        fill: "#8A5300",
        text: "#6B4100",
        soft: "#FDF3E1",
        border: "#EBC98E",
        panelBg: "#FFFBF3",
        panelBorder: "#EBC98E",
      },
      failed: {
        solid: "#B42318",
        text: "#7A1810",
        soft: "#FDECEA",
        border: "#F1B4AD",
        panelBg: "#FDECEA",
        panelBorder: "#F1B4AD",
        badgeBg: "#FFFFFF",
      },
    },
    match: {
      exact: {
        bg: "#0A7A55",
        fg: "#FFFFFF",
        rowBg: "#FFFFFF",
        rowBorder: "#E3E5EC",
        rowBorderStyle: "solid",
      },
      fallback: {
        bg: "#8A5300",
        fg: "#FFFFFF",
        rowBg: "#FDF3E1",
        rowBorder: "#B87A1E",
        rowBorderStyle: "dashed",
        meta: "#6B4100",
      },
    },
    risk: { tileBg: "#8A5300", tileFg: "#FFFFFF" },
  },

  font: {
    family: { sans: "Inter, system-ui, sans-serif" },
    weight: { regular: 400, medium: 500, semibold: 600, bold: 700 },
    size: {
      caption: 13,
      meta: 14,
      small: 15,
      body: 16,
      lead: 17,
      h3: 18,
      h2: 20,
      h1Mobile: 26,
      titleMobile: 28,
      h1: 34,
      display: 48,
    },
    lineHeight: { tight: 1.15, mobile: 1.45, body: 1.5, display: 1 },
    tracking: { title: "-0.02em", pill: "0.04em", eyebrow: "0.06em", eyebrowWide: "0.1em" },
  },

  space: {
    0: 0,
    0.5: 2,
    1: 4,
    1.5: 6,
    2: 8,
    2.5: 10,
    3: 12,
    3.5: 14,
    4: 16,
    4.5: 18,
    5: 20,
    6: 24,
    7: 28,
    8: 32,
    10: 40,
    12: 48,
    14: 56,
    16: 64,
  },

  radius: { xs: 6, sm: 8, md: 10, lg: 12, xl: 14, pill: 999 },

  shadow: { card: "0 1px 2px rgba(20, 22, 31, 0.04)" },

  size: {
    control: 44,
    controlLg: 52,
    rowWeb: 64,
    rowMobile: 68,
    panelRowMobile: 60,
    header: 64,
    riskTileW: 128,
    riskTileH: 112,
    dot: 8,
    swatch: 20,
    logo: 28,
    icon: { xs: 14, sm: 16, md: 18, lg: 20, xl: 22, alert: 28 },
  },

  border: { width: 1, focusInput: 2, focusRing: 3, focusOffset: 2 },

  layout: {
    containerSearch: 1040,
    containerProfile: 1120,
    gutter: 24,
    gutterMobile: 16,
    panelMin: 420,
    stateCardMin: 280,
    breakpoint: { sm: 640, md: 768, lg: 1024 },
  },
} as const;

export type Tokens = typeof tokens;
