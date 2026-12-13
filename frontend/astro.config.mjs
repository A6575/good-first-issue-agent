import { defineConfig } from "astro/config";

// Sitio estático en GitHub Pages (proyecto: https://a6575.github.io/good-first-issue-agent/).
// El backend vive aparte, en Render; aquí solo hay HTML, CSS y un poco de JS.
export default defineConfig({
  site: "https://a6575.github.io",
  base: "/good-first-issue-agent",
  output: "static",
});
