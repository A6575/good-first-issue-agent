/**
 * Tiny i18n layer: Spanish and English, no dependencies.
 *
 * Markup ships with the Spanish text. `applyLocale` rewrites every element
 * that carries `data-i18n`, `data-i18n-placeholder` or `data-i18n-aria-label`.
 */

export type Locale = "es" | "en";

const messages = {
  es: {
    "app.title": "good-first-issue-agent · busca tu primer issue",
    "app.description":
      "Recomendaciones de issues reales de GitHub para empezar a contribuir. Filtra por tus habilidades y tu lenguaje.",
    "app.tagline": "agente + caché · $0/mes",
    "app.intro1": "Dime qué sabes y te busco un issue para empezar hoy.",
    "app.intro2":
      "Salen issues reales de GitHub, sin responsable y con el repositorio activo. Cada tarjeta trae el motivo de la recomendación.",
    "app.footer":
      "Datos de la API de GitHub. Si la API en Render está dormida, la primera búsqueda puede tardar hasta un minuto.",
    "form.skillsLabel": "Tus habilidades",
    "form.skillsPlaceholder": "sé python y quiero ayudar con docs",
    "form.skillsHint": "Escríbelo como quieras: lenguajes, herramientas o tareas.",
    "form.languageLabel": "Lenguaje (opcional)",
    "form.languagePlaceholder": "cualquiera",
    "form.languageHint": "Lista de lenguajes de GitHub (Linguist).",
    "form.submit": "./buscar",
    "form.submitLabel": "Buscar issues para mí",
    "form.langSwitch": "Switch to English",
    "results.label": "Recomendaciones",
    "card.comments": "{n} comentarios",
    "card.view": "Ver issue",
    "status.checking": "comprobando el agente en vivo…",
    "status.live": "agente en vivo, listo para buscar.",
    "status.dormant":
      "el agente en vivo está dormido. La primera búsqueda puede tardar hasta un minuto.",
    "status.busy": "consultando GitHub y el agente…",
    "status.writing": "escribiendo recomendaciones…",
    "status.done": "listo.",
    "status.doneRules": "listo (algunos motivos vienen de las reglas).",
    "status.quota": " Te quedan {n} búsquedas hoy.",
    "status.empty": "no encontré issues para eso. Prueba con otros temas.",
    "status.needSkill": "escribe al menos una habilidad.",
    "status.rateLimited": "demasiadas búsquedas. Espera {n} s y vuelve a intentar.",
    "status.quotaExhausted":
      "ya no te quedan búsquedas hoy. Vuelve después de medianoche UTC.",
    "status.githubDown": "GitHub no responde ahora mismo. Prueba en un minuto.",
    "status.timeout": "la API tardó demasiado. Vuelve a intentarlo.",
    "status.network": "no pude hablar con la API. Revisa tu conexión.",
    "status.snapshot": "estos {n} issues vienen del resumen nocturno ({when}).",
  },
  en: {
    "app.title": "good-first-issue-agent · find your first issue",
    "app.description":
      "Real GitHub issues to start contributing. Filter by your skills and your language.",
    "app.tagline": "agent + cache · $0/month",
    "app.intro1": "Tell me what you know and I will find an issue you can start today.",
    "app.intro2":
      "These are real GitHub issues with no assignee, from active repositories. Every card says why it was picked.",
    "app.footer":
      "Data from the GitHub API. If the API on Render is asleep, the first search can take up to one minute.",
    "form.skillsLabel": "Your skills",
    "form.skillsPlaceholder": "I know python and want to help with docs",
    "form.skillsHint": "Write it your way: languages, tools or tasks.",
    "form.languageLabel": "Language (optional)",
    "form.languagePlaceholder": "any",
    "form.languageHint": "GitHub language list (Linguist).",
    "form.submit": "./search",
    "form.submitLabel": "Find issues for me",
    "form.langSwitch": "Cambiar a español",
    "results.label": "Recommendations",
    "card.comments": "{n} comments",
    "card.view": "View issue",
    "status.checking": "checking the live agent…",
    "status.live": "live agent, ready to search.",
    "status.dormant": "the live agent is asleep. The first search can take up to one minute.",
    "status.busy": "asking GitHub and the agent…",
    "status.writing": "writing recommendations…",
    "status.done": "done.",
    "status.doneRules": "done (some reasons come from the rules).",
    "status.quota": " {n} searches left today.",
    "status.empty": "I found no issues for that. Try other topics.",
    "status.needSkill": "write at least one skill.",
    "status.rateLimited": "too many searches. Wait {n} s and try again.",
    "status.quotaExhausted": "you have no searches left today. Come back after UTC midnight.",
    "status.githubDown": "GitHub is not answering right now. Try again in a minute.",
    "status.timeout": "the API took too long. Please try again.",
    "status.network": "I could not reach the API. Check your connection.",
    "status.snapshot": "these {n} issues come from the nightly snapshot ({when}).",
  },
} satisfies Record<Locale, Record<string, string>>;

export type MessageKey = keyof (typeof messages)["es"];
export type MessageVars = Record<string, string | number>;

const STORAGE_KEY = "gfi-locale";

/** Saved choice first, then the browser language. Spanish is the default. */
export function detectLocale(): Locale {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "es" || saved === "en") return saved;
  } catch {
    /* storage can be blocked: fall through to the browser language */
  }
  const browser = (navigator.language || "es").toLowerCase();
  return browser.startsWith("es") ? "es" : "en";
}

export function saveLocale(locale: Locale): void {
  try {
    localStorage.setItem(STORAGE_KEY, locale);
  } catch {
    /* storage can be blocked: the choice then lasts one page load */
  }
}

let current: Locale = "es";

export function getLocale(): Locale {
  return current;
}

/** Translate one key and fill `{name}` placeholders. */
export function msg(key: MessageKey, vars: MessageVars = {}, locale: Locale = current): string {
  const table: Record<string, string> = messages[locale];
  const template = table[key] ?? messages.es[key] ?? key;
  return template.replace(/\{(\w+)\}/g, (_, name: string) => String(vars[name] ?? ""));
}

/** Rewrite the text of every marked element inside `root`. */
export function localize(root: ParentNode = document): void {
  for (const el of root.querySelectorAll<HTMLElement>("[data-i18n]")) {
    el.textContent = msg(el.dataset.i18n as MessageKey);
  }
  for (const el of root.querySelectorAll<HTMLElement>("[data-i18n-placeholder]")) {
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
      el.placeholder = msg(el.dataset.i18nPlaceholder as MessageKey);
    }
  }
  for (const el of root.querySelectorAll<HTMLElement>("[data-i18n-aria-label]")) {
    el.setAttribute("aria-label", msg(el.dataset.i18nAriaLabel as MessageKey));
  }
  for (const el of root.querySelectorAll<HTMLElement>("[data-lang-toggle]")) {
    el.textContent = current === "es" ? "EN" : "ES";
    el.setAttribute("aria-label", msg("form.langSwitch"));
  }
}

/** Set the language, update the DOM and remember the choice. */
export function applyLocale(locale: Locale, root: ParentNode = document): void {
  current = locale;
  document.documentElement.lang = locale;
  document.title = msg("app.title");
  const description = document.querySelector<HTMLMetaElement>('meta[name="description"]');
  if (description) description.content = msg("app.description");
  localize(root);
}
