import type { ReactNode } from "react";
import { Inter } from "next/font/google";

import { AuthProvider } from "@/features/auth/AuthProvider";
import { QueryProvider } from "@/lib/QueryProvider";

import "@property/design-tokens/tokens.css";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-sans",
  display: "swap",
});

export const metadata = {
  title: "NYC Due Diligence",
  description: "Property due diligence for New York City.",
};

export default function RootLayout({ children }: { children: ReactNode }): React.ReactElement {
  return (
    <html lang="en" className={inter.variable}>
      <body>
        <QueryProvider>
          <AuthProvider>{children}</AuthProvider>
        </QueryProvider>
      </body>
    </html>
  );
}
