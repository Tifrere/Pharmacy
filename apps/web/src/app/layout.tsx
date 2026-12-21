import { tx } from "@/lib/i18n";
import "./globals.css";
import type { Metadata } from "next";
import LangGate from "@/components/LangGate";

export const metadata: Metadata = {
  title: tx("NEURYNEX Pharmacy"),
  description: tx("Pharmacy Management & Intelligence"),
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body><LangGate>{children}</LangGate></body>
    </html>
  );
}
