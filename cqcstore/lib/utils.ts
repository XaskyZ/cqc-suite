/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
