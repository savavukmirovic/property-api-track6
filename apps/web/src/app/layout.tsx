import type { ReactNode } from "react";

import { cssVariables } from "@property/design-tokens";

import "./globals.css";

export const metadata = {
  title: "NYC Due Diligence",
  description: "Property due diligence for New York City.",
};

export default function RootLayout({ children }: { children: ReactNode }): React.ReactElement {
  return (
    <html lang="en">
      <body>
        <style>{cssVariables()}</style>
        {children}
      </body>
    </html>
  );
}
