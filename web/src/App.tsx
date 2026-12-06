import { useEffect, useState } from 'react';
import { Github, Menu, X } from 'lucide-react';
import ClickSpark from '@/components/ClickSpark';
import { HeroSection } from '@/components/HeroSection';
import { MetricsAndStack } from '@/components/MetricsAndStack';
import { ReframeModesSection } from '@/components/ReframeModesSection';
import { PipelineSection } from '@/components/PipelineSection';
import { QuickstartMcpSection } from '@/components/QuickstartMcpSection';
import { PrivacyAndLicenseSection } from '@/components/PrivacyAndLicenseSection';
import { GITHUB_URL, PACKAGE_VERSION } from '@/data/quikClipData';

const NAV_LINKS = [
  { label: 'Overview', href: '#overview' },
  { label: 'Clip styles', href: '#modes' },
  { label: 'Pipeline', href: '#pipeline' },
  { label: 'CLI & MCP', href: '#mcp' },
  { label: 'Privacy & License', href: '#privacy' }
];

function QuiKClipMark() {
  return (
    <svg viewBox="0 0 24 24" fill="none" className="h-5 w-5 text-text-primary" aria-hidden="true">
      <rect x="4" y="2" width="16" height="20" rx="3.5" stroke="currentColor" strokeWidth="1.75" />
      <path d="M10 8.5L16 12L10 15.5V8.5Z" fill="var(--color-accent)" />
    </svg>
  );
}

export default function App() {
  const [activeHref, setActiveHref] = useState('#overview');
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const ids = ['overview', 'modes', 'pipeline', 'mcp', 'privacy'];
    const elements = ids
      .map(id => document.getElementById(id))
      .filter((el): el is HTMLElement => Boolean(el));

    if (!elements.length || typeof IntersectionObserver === 'undefined') return;

    const observer = new IntersectionObserver(
      entries => {
        const visible = entries
          .filter(entry => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible?.target.id) {
          setActiveHref(`#${visible.target.id}`);
        }
      },
      { rootMargin: '-25% 0px -55% 0px', threshold: [0.1, 0.35, 0.6] }
    );

    elements.forEach(el => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  return (
    <ClickSpark
      sparkColor={['#FF0033', '#9146FF', '#F4F4F5']}
      sparkSize={8}
      sparkRadius={16}
      sparkCount={7}
      duration={360}
    >
      <div className="min-h-screen bg-bg-base text-text-primary">
      <header className="sticky top-0 z-50 border-b border-border-hairline bg-bg-base/90 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-6">
          <a
            href="#overview"
            className="inline-flex items-center gap-2.5 rounded-md text-sm font-semibold text-text-primary transition-transform duration-150 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
          >
            <QuiKClipMark />
            <span>QuiK-Clip</span>
          </a>

          <nav className="hidden items-center gap-6 md:flex" aria-label="Primary navigation">
            {NAV_LINKS.map(item => {
              const active = activeHref === item.href;
              return (
                <a
                  key={item.href}
                  href={item.href}
                  onClick={() => setActiveHref(item.href)}
                  className={`rounded-md text-sm transition-colors duration-150 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40 ${
                    active ? 'text-text-primary' : 'text-text-secondary hover:text-text-primary'
                  }`}
                >
                  {item.label}
                </a>
              );
            })}
          </nav>

          <div className="flex items-center gap-3">
            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-8 items-center gap-2 rounded-lg border border-border-strong bg-bg-surface px-3 text-xs font-medium text-text-primary transition-colors duration-150 hover:bg-bg-hover active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
            >
              <Github className="h-4 w-4 text-text-secondary" strokeWidth={1.5} aria-hidden="true" />
              <span>GitHub</span>
            </a>

            <button
              type="button"
              onClick={() => setMenuOpen(prev => !prev)}
              aria-label={menuOpen ? 'Close menu' : 'Open menu'}
              aria-expanded={menuOpen}
              className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-border-strong bg-bg-surface text-text-primary transition-colors duration-150 hover:bg-bg-hover active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40 md:hidden"
            >
              {menuOpen ? (
                <X className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <Menu className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>

        {menuOpen && (
          <nav
            className="border-t border-border-hairline bg-bg-base px-6 py-3 md:hidden"
            aria-label="Mobile navigation"
          >
            <div className="flex flex-col gap-1">
              {NAV_LINKS.map(item => (
                <a
                  key={item.href}
                  href={item.href}
                  onClick={() => {
                    setActiveHref(item.href);
                    setMenuOpen(false);
                  }}
                  className="rounded-lg px-2 py-2 text-sm text-text-secondary transition-colors duration-150 hover:bg-bg-hover hover:text-text-primary active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
                >
                  {item.label}
                </a>
              ))}
            </div>
          </nav>
        )}
      </header>

      <main>
        <HeroSection />
        <MetricsAndStack />
        <ReframeModesSection />
        <PipelineSection />
        <QuickstartMcpSection />
        <PrivacyAndLicenseSection />
      </main>

      <footer className="border-t border-border-hairline bg-bg-base py-8">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-4 px-6 text-xs text-text-muted sm:flex-row sm:items-center">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <span className="inline-flex items-center gap-2">
              <QuiKClipMark />
              <span className="font-medium text-text-primary">QuiK-Clip</span>
              <span className="tabular-nums text-text-secondary">v{PACKAGE_VERSION}</span>
            </span>
            <span className="sm:border-l sm:border-border-hairline sm:pl-4">
              <a
                href="#privacy"
                onClick={() => setActiveHref('#privacy')}
                className="rounded-md text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
              >
                Privacy Policy
              </a>
            </span>
            <span className="sm:border-l sm:border-border-hairline sm:pl-4">
              <a
                href="#license"
                onClick={() => setActiveHref('#privacy')}
                className="rounded-md text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
              >
                MIT License
              </a>
            </span>
            <span className="sm:border-l sm:border-border-hairline sm:pl-4">
              Local-first stream clipper and MCP server
            </span>
          </div>
          <a
            href={GITHUB_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-md text-xs text-text-secondary transition-colors duration-150 hover:text-text-primary active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
          >
            <Github className="h-4 w-4 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
            <span>github.com/kyrdevv/QuiK-Clip</span>
          </a>
        </div>
      </footer>
    </div>
    </ClickSpark>
  );
}
