import { Github, Linkedin } from "lucide-react";
import type { ReactNode } from "react";
import { isConfiguredUrl, siteConfig } from "../siteConfig";

function ProfileLink({ url, label, icon }: { url: string; label: string; icon: ReactNode }) {
  if (!isConfiguredUrl(url)) {
    // Placeholder not replaced yet: show the label, but never link to a fake address.
    return (
      <span className="footer-link is-placeholder" title={`${label} link not configured yet`}>
        {label} {icon}
      </span>
    );
  }
  return (
    <a className="footer-link" href={url} target="_blank" rel="noopener noreferrer">
      {label} {icon}
    </a>
  );
}

export function Footer() {
  return (
    <footer className="site-footer">
      <span>
        Built by <strong>{siteConfig.author}</strong>
      </span>
      <span className="footer-links">
        <ProfileLink url={siteConfig.linkedinUrl} label="LinkedIn" icon={<Linkedin size={15} aria-hidden />} />
        <ProfileLink url={siteConfig.githubUrl} label="GitHub" icon={<Github size={15} aria-hidden />} />
      </span>
    </footer>
  );
}
