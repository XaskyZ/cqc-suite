/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Общие шрифты и текст для картинок бота (карточка профиля, герои, баннер).
// DejaVu вшит в assets/fonts; для иероглифов в никах (花吹雪, 亗, やは…) — системный Noto CJK, если установлен
// (на VPS: apt install fonts-noto-cjk). Декоративные «буквы» (ＨＵＭＡＮ, 𝐔𝐌𝐁𝐑𝐄𝐋𝐋𝐀) приводим NFKC к обычным.
import fs from 'node:fs';
import path from 'node:path';
import { GlobalFonts } from '@napi-rs/canvas';
import { ROOT } from './config.js';

const FONTS = path.join(ROOT, 'assets', 'fonts');
GlobalFonts.registerFromPath(path.join(FONTS, 'DejaVuSans.ttf'), 'CardSans');
GlobalFonts.registerFromPath(path.join(FONTS, 'DejaVuSans-Bold.ttf'), 'CardSansB');

const CJK_CANDIDATES = [
  ['/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'],
  ['C:/Windows/Fonts/msyhbd.ttc', 'C:/Windows/Fonts/msyh.ttc'],
];
let cjk = false;
for (const [bold, regular] of CJK_CANDIDATES) {
  if (fs.existsSync(bold) && fs.existsSync(regular)) {
    GlobalFonts.registerFromPath(bold, 'CardCJKB');
    GlobalFonts.registerFromPath(regular, 'CardCJK');
    cjk = true;
    break;
  }
}

/** Жирный / обычный — с запасным шрифтом для иероглифов. */
export const FB = cjk ? 'CardSansB, CardCJKB' : 'CardSansB';
export const FR = cjk ? 'CardSans, CardCJK' : 'CardSans';

/** Ник для картинки: «ＨＵＭＡＮ» → «HUMAN», математические/стилизованные буквы → обычные. */
export const cleanName = (s) => String(s ?? '').normalize('NFKC').replace(/\s+/g, ' ').trim();

const COUNTRIES = {
  KZ: 'Казахстан', RU: 'Россия', KG: 'Кыргызстан', UZ: 'Узбекистан', TJ: 'Таджикистан', TM: 'Туркменистан', BY: 'Беларусь',
  UA: 'Украина', AZ: 'Азербайджан', AM: 'Армения', GE: 'Грузия', MN: 'Монголия', TR: 'Турция', ID: 'Индонезия',
  PH: 'Филиппины', MY: 'Малайзия', SG: 'Сингапур', TH: 'Таиланд', VN: 'Вьетнам', MM: 'Мьянма', KH: 'Камбоджа', CN: 'Китай',
  US: 'США', DE: 'Германия',
};
/** «ID» → «Индонезия» (код страны иначе путается с игровым ID). */
export const countryName = (code) => (code ? COUNTRIES[String(code).toUpperCase()] ?? code : null);
