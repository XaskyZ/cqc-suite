/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "MLBB Store — алмазы для следующей победы",
  description: "Прототип магазина Mobile Legends: выбор пакета, подтверждение аккаунта и история тестовых заказов.",
  icons: {
    icon: "/gem.svg",
    shortcut: "/gem.svg",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ru">
      <body className="antialiased">{children}</body>
    </html>
  );
}
