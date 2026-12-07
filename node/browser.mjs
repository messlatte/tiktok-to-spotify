// Starts a plain headless browser for the TikTok pages: muted, fresh profile, no login, no stealth plugin.
// Uses the installed Google Chrome when there is one, otherwise Playwright's own Chromium
// (installed with `npx playwright install chromium`). TTS_BROWSER_CHANNEL=bundled skips Chrome.
import { chromium } from "playwright";
import { t } from "./i18n.mjs";

export async function launchBrowser({ headless = true, extraArgs = [] } = {}) {
  const args = ["--mute-audio", ...extraArgs];
  const channel = process.env.TTS_BROWSER_CHANNEL || "chrome";
  if (channel !== "bundled") {
    try {
      return await chromium.launch({ channel, headless, args });
    } catch {
      // no installed Chrome: try Playwright's Chromium below
    }
  }
  try {
    return await chromium.launch({ headless, args });
  } catch (e) {
    const error = new Error(t("browser.missing", { install: "npx playwright install chromium" }));
    error.cause = e;
    throw error;
  }
}
