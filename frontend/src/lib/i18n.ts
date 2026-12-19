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
      "Datos de la API de GitHub. Cada búsqueda consulta issues reales y puede tardar unos segundos.",
    "form.skillsLabel": "Tus habilidades",
    "form.skillsPlaceholder": "sé python y quiero ayudar con docs",
    "form.skillsHint": "Escríbelo como quieras: lenguajes, herramientas o tareas.",
    "form.languageLabel": "Lenguaje (opcional)",
    "form.languagePlaceholder": "cualquiera",
    "form.languageHint": "Lista de lenguajes de GitHub (Linguist).",
    "form.submit": "./buscar",
    "form.submitLabel": "Buscar issues para mí",
    "form.cancel": "./cancelar",
    "form.cancelLabel": "Cancelar búsqueda",
    "form.topicsLabel": "Tema (opcional)",
    "form.starsLabel": "Estrellas del repo",
    "form.starsAny": "Cualquiera",
    "form.starsSmall": "< 500 ★",
    "form.starsMedium": "500 – 5k ★",
    "form.starsLarge": "> 5k ★",
    "form.sortLabel": "Ordenar por",
    "form.sortRelevance": "Relevancia",
    "form.sortRecent": "Más recientes",
    "form.sortFewestComments": "Menos comentarios",
    "form.langSwitch": "Switch to English",
    "toolbar.results": "Resultados",
    "toolbar.saved": "Guardados ({n})",
    "toolbar.copyLink": "Copiar enlace",
    "toolbar.copied": "¡Enlace copiado!",
    "trace.title": "trace · cómo respondió el agente",
    "trace.provider": "proveedor",
    "trace.latency": "latencia",
    "trace.repos": "repos revisados",
    "trace.cache": "cache hits",
    "trace.fallback": "fallback",
    "results.label": "Recomendaciones",
    "results.savedEmpty": "Todavía no guardaste ningún issue.",
    "card.comments": "{n} comentarios",
    "card.view": "Ver issue",
    "card.save": "Guardar",
    "card.saved": "★ Guardado",
    "card.working": "● Revisando",
    "status.cancelled": "búsqueda cancelada.",
    "status.savedView": "mostrando {n} issues guardados en este navegador.",
    "status.checking": "comprobando el agente en vivo…",
    "status.live": "agente en vivo, listo para buscar.",
    "status.dormant":
      "el agente en vivo no responde ahora. La búsqueda puede tardar un poco más.",
    "status.busy": "consultando GitHub y el agente…",
    "status.writing": "escribiendo recomendaciones…",
    "status.done": "listo.",
    "status.doneRules": "listo (algunos motivos vienen de las reglas).",
    "status.quota": " Te quedan {n} búsquedas hoy.",
    "status.liveNoAi":
      "agente en vivo; la IA no está configurada, así que los motivos salen de las reglas.",
    "status.liveNoBudget":
      "agente en vivo; hoy ya no quedan explicaciones de IA, así que los motivos salen de las reglas. Se reinician a las 00:00 UTC.",
    "status.fallbackBudget":
      " No quedan explicaciones de IA hoy (se reinician a las 00:00 UTC); los motivos vienen de las reglas.",
    "status.fallbackNoLlm":
      " La IA no está configurada; los motivos vienen de las reglas.",
    "status.fallbackRateLimit":
      " La IA alcanzó su límite de peticiones; los motivos vienen de las reglas.",
    "status.fallbackParse":
      " No pude leer la respuesta de la IA; los motivos vienen de las reglas.",
    "status.fallbackError":
      " La IA falló; los motivos vienen de las reglas.",
    "status.fallbackGeneric": " Algunos motivos vienen de las reglas.",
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
      "Data from the GitHub API. Each search reads real issues and can take a few seconds.",
    "form.skillsLabel": "Your skills",
    "form.skillsPlaceholder": "I know python and want to help with docs",
    "form.skillsHint": "Write it your way: languages, tools or tasks.",
    "form.languageLabel": "Language (optional)",
    "form.languagePlaceholder": "any",
    "form.languageHint": "GitHub language list (Linguist).",
    "form.submit": "./search",
    "form.submitLabel": "Find issues for me",
    "form.cancel": "./cancel",
    "form.cancelLabel": "Cancel search",
    "form.topicsLabel": "Topic (optional)",
    "form.starsLabel": "Repo stars",
    "form.starsAny": "Any",
    "form.starsSmall": "< 500 ★",
    "form.starsMedium": "500 – 5k ★",
    "form.starsLarge": "> 5k ★",
    "form.sortLabel": "Sort by",
    "form.sortRelevance": "Relevance",
    "form.sortRecent": "Most recent",
    "form.sortFewestComments": "Fewest comments",
    "form.langSwitch": "Cambiar a español",
    "toolbar.results": "Results",
    "toolbar.saved": "Saved ({n})",
    "toolbar.copyLink": "Copy link",
    "toolbar.copied": "Link copied!",
    "trace.title": "trace · how the agent answered",
    "trace.provider": "provider",
    "trace.latency": "latency",
    "trace.repos": "repos checked",
    "trace.cache": "cache hits",
    "trace.fallback": "fallback",
    "results.label": "Recommendations",
    "results.savedEmpty": "You have not saved any issues yet.",
    "card.comments": "{n} comments",
    "card.view": "View issue",
    "card.save": "Save",
    "card.saved": "★ Saved",
    "card.working": "● Working",
    "status.cancelled": "search cancelled.",
    "status.savedView": "showing {n} issues saved in this browser.",
    "status.checking": "checking the live agent…",
    "status.live": "live agent, ready to search.",
    "status.dormant": "the live agent is not answering now. The search can take a little longer.",
    "status.busy": "asking GitHub and the agent…",
    "status.writing": "writing recommendations…",
    "status.done": "done.",
    "status.doneRules": "done (some reasons come from the rules).",
    "status.quota": " {n} searches left today.",
    "status.liveNoAi":
      "live agent; AI is not configured, so the reasons come from the rules.",
    "status.liveNoBudget":
      "live agent; no AI explanations are left today, so the reasons come from the rules. They reset at 00:00 UTC.",
    "status.fallbackBudget":
      " No AI explanations are left today (they reset at 00:00 UTC); the reasons come from the rules.",
    "status.fallbackNoLlm": " AI is not configured; the reasons come from the rules.",
    "status.fallbackRateLimit":
      " AI reached its request limit; the reasons come from the rules.",
    "status.fallbackParse":
      " I could not read the AI answer; the reasons come from the rules.",
    "status.fallbackError": " AI failed; the reasons come from the rules.",
    "status.fallbackGeneric": " Some reasons come from the rules.",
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
