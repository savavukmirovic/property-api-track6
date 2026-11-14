import "@property/design-tokens/tokens.css";
import "./preview.css";

import type { Preview } from "@storybook/nextjs-vite";

const preview: Preview = {
  parameters: {
    layout: "padded",
    nextjs: { appDirectory: true },
  },
};

export default preview;
