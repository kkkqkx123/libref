// Element Plus locale follows the active UI locale. Both packs ship in the
// initial bundle: element-plus itself statically imports the English pack
// (hooks/use-locale falls back to it), so a dynamic import cannot split it
// into a lazy chunk and only produces a bundler warning.
import { ref, watch } from 'vue';
import type { Language } from 'element-plus/es/locale';
import en from 'element-plus/es/locale/lang/en';
import zhCn from 'element-plus/es/locale/lang/zh-cn';
import { locale, type Locale } from './index';

const cache: Record<Locale, Language> = { 'zh-CN': zhCn, en };

export const elementLocale = ref<Language>(zhCn);

async function resolve(next: Locale): Promise<Language> {
  return cache[next] ?? zhCn;
}

void resolve(locale.value).then((value) => {
  elementLocale.value = value;
});

watch(locale, async (next) => {
  const value = await resolve(next);
  if (locale.value === next) elementLocale.value = value;
});
