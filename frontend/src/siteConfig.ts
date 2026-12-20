/**
 * Site-wide settings. The footer only links a URL that passes
 * isConfiguredUrl(); anything else is shown as a plain label.
 */
export const siteConfig = {
  appName: "SkillLoop",
  tagline: "Practice. Improve. Repeat.",
  coachName: "Nova",
  coachTitle: "Nova, your practice coach",
  author: "Junaid Aftab",
  linkedinUrl: "https://www.linkedin.com/in/junaidaftab11/",
  githubUrl: "https://github.com/Dj112002",
};

/** True only for a real http(s) URL, so placeholders are never rendered as links. */
export function isConfiguredUrl(url: string): boolean {
  return /^https?:\/\/\S+$/i.test(url) && !url.includes("YOUR_");
}
