import { useEffect, useState } from 'react';
import { ArrowUpRight, Github, Menu, Package, X } from 'lucide-react';
import { AnimatePresence, motion } from 'motion/react';
import { ShinyText } from '@/components/reactbits';
import { HeroSection } from './components/HeroSection';
import { MetricsAndStack } from './components/MetricsAndStack';
import { SuggestedWorkflowSection } from './components/SuggestedWorkflowSection';
import { ReframeModesSection } from './components/ReframeModesSection';
import { StudioAndObsSection } from './components/StudioAndObsSection';
import { PipelineSection } from './components/PipelineSection';
import { QuickstartMcpSection } from './components/QuickstartMcpSection';
import { PrivacyAndLicenseSection } from './components/PrivacyAndLicenseSection';
import {
  GITHUB_URL,
  HERO_DEFAULT_MODE,
  PACKAGE_VERSION,
  type ReframeModeId
} from './data/quikClipData';

const PYPI_URL = 'https://pypi.org/project/quik-clip-mcp/';

const NAV_LINKS = [
  { label: 'Overview', href: '#overview' },
  { label: 'Workflow', href: '#workflow' },
  { label: 'Modes', href: '#modes' },
  { label: 'Studio', href: '#studio' },
  { label: 'Pipeline', href: '#pipeline' },
  { label: 'MCP', href: '#mcp' },
  { label: 'Privacy', href: '#privacy' }
] as const;

const SECTION_IDS = [
  'overview',
  'workflow',
  'modes',
  'studio',
  'pipeline',
  'mcp',
  'privacy'
] as const;

function QuiKClipMark() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      className="h-5 w-5 shrink-0 text-text-primary"
      aria-hidden="true"
    >
      <rect
        x="4"
        y="2"
        width="16"
        height="20"
        rx="3.5"
        stroke="currentColor"
        strokeWidth="1.75"
      />
      <path d="M10 8.5L16 12L10 15.5V8.5Z" fill="var(--color-accent)" />
    </svg>
  );
}

function SectionDotDivider() {
  return (
    <div className="bg-bg-base py-1" aria-hidden="true">
      <div className="section-dot-divider mx-auto max-w-6xl" />
    </div>
  );
}

export default function App() {
  const [activeHref, setActiveHref] = useState<string>('#overview');
  const [heroModeId, setHeroModeId] = useState<ReframeModeId>(HERO_DEFAULT_MODE);
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => {
      setScrolled(window.scrollY > 20);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    if (!menuOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenuOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [menuOpen]);

  useEffect(() => {
    const elements = SECTION_IDS.map(id => document.getElementById(id)).filter(
      (el): el is HTMLElement => Boolean(el)
    );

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
      { rootMargin: '-22% 0px -55% 0px', threshold: [0.1, 0.35, 0.6] }
    );

    elements.forEach(el => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  const handlePreviewInMonitor = (modeId: ReframeModeId) => {
    setHeroModeId(modeId);
    setActiveHref('#overview');
    const overviewEl = document.getElementById('overview');
    if (overviewEl) {
      overviewEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  return (
    <div className="min-h-screen bg-bg-base text-text-primary">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:inline-flex focus:min-h-[44px] focus:items-center focus:rounded-lg focus:border focus:border-border-strong focus:bg-bg-elevated focus:px-4 focus:text-sm focus:font-medium focus:text-text-primary focus:outline-2 focus:outline-offset-2 focus:outline-text-primary"
      >
        Skip to content
      </a>

      <header
        className={`fixed inset-x-0 top-0 z-50 border-b transition-[background-color,border-color] duration-200 ${
          scrolled || menuOpen
            ? 'surface-glass border-x-0 border-t-0 border-border-hairline'
            : 'border-transparent bg-bg-base/45 backdrop-blur-sm'
        }`}
      >
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-4 px-6">
          <a
            href="#overview"
            onClick={() => setActiveHref('#overview')}
            className="font-display inline-flex min-h-[44px] items-center gap-2.5 rounded-md text-sm font-semibold text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
          >
            <QuiKClipMark />
            <span>QuiK-Clip</span>
            <span className="hidden items-center rounded-md border border-accent-border bg-accent-soft px-2 py-0.5 shadow-[0_0_18px_-4px_var(--color-aura-crimson)] sm:inline-flex">
              <ShinyText
                color="#F5F4F8"
                shineColor="#F59E0B"
                speed={2.8}
                delay={2.2}
                className="font-mono text-[11px] font-medium tabular"
              >
                v{PACKAGE_VERSION}
              </ShinyText>
            </span>
          </a>

          <nav
            className="hidden items-center gap-1 md:flex"
            aria-label="Primary navigation"
          >
            {NAV_LINKS.map(item => {
              const active = activeHref === item.href;
              return (
                <a
                  key={item.href}
                  href={item.href}
                  onClick={() => setActiveHref(item.href)}
                  aria-current={active ? 'location' : undefined}
                  className={`inline-flex min-h-[44px] items-center rounded-md px-3 text-sm transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                    active
                      ? 'font-medium text-text-primary'
                      : 'text-text-secondary hover:text-text-primary'
                  }`}
                >
                  {item.label}
                </a>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="btn-secondary group inline-flex h-11 min-h-[44px] min-w-[44px] items-center justify-center gap-2 rounded-lg px-3.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              <Github
                className="h-4 w-4 shrink-0 text-text-secondary transition-colors duration-150 group-hover:text-text-primary"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <span>GitHub</span>
              <ArrowUpRight
                className="h-3.5 w-3.5 shrink-0 text-text-muted transition-transform duration-150 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-text-primary"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <span className="sr-only"> (opens in new tab)</span>
            </a>

            <button
              type="button"
              onClick={() => setMenuOpen(prev => !prev)}
              aria-label={menuOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={menuOpen}
              aria-controls="mobile-navigation"
              className="btn-secondary inline-flex h-11 w-11 min-h-[44px] min-w-[44px] cursor-pointer items-center justify-center rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary md:hidden"
            >
              {menuOpen ? (
                <X className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Menu className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>

        <AnimatePresence initial={false}>
          {menuOpen && (
            <motion.nav
              id="mobile-navigation"
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.18, ease: [0.32, 0.72, 0, 1] }}
              className="border-t border-border-hairline bg-bg-base/95 px-6 py-3 backdrop-blur-xl md:hidden"
              aria-label="Mobile navigation"
            >
              <div className="flex flex-col gap-1">
                {NAV_LINKS.map(item => {
                  const active = activeHref === item.href;
                  return (
                    <a
                      key={item.href}
                      href={item.href}
                      onClick={() => {
                        setActiveHref(item.href);
                        setMenuOpen(false);
                      }}
                      aria-current={active ? 'location' : undefined}
                      className={`flex min-h-[44px] items-center rounded-lg px-3 text-sm transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                        active
                          ? 'bg-bg-raised font-medium text-text-primary'
                          : 'text-text-secondary hover:bg-bg-elevated hover:text-text-primary'
                      }`}
                    >
                      {item.label}
                    </a>
                  );
                })}
              </div>
            </motion.nav>
          )}
        </AnimatePresence>
      </header>

      <main id="main-content">
        <HeroSection modeId={heroModeId} onModeChange={setHeroModeId} />
        <MetricsAndStack />
        <SectionDotDivider />
        <SuggestedWorkflowSection />
        <SectionDotDivider />
        <ReframeModesSection onPreviewInMonitor={handlePreviewInMonitor} />
        <SectionDotDivider />
        <StudioAndObsSection />
        <SectionDotDivider />
        <PipelineSection />
        <SectionDotDivider />
        <QuickstartMcpSection />
        <SectionDotDivider />
        <PrivacyAndLicenseSection />
      </main>

      <footer className="border-t border-border-hairline bg-bg-base py-8">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-4 px-6 text-xs text-text-muted sm:flex-row sm:items-center">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <span className="inline-flex min-h-[44px] items-center gap-2">
              <QuiKClipMark />
              <span className="font-display font-semibold text-text-primary">
                QuiK-Clip
              </span>
              <span className="rounded border border-border-hairline bg-bg-surface px-1.5 py-0.5 font-mono text-[11px] tabular text-text-secondary">
                v{PACKAGE_VERSION}
              </span>
            </span>

            <a
              href="#privacy"
              onClick={() => setActiveHref('#privacy')}
              className="inline-flex min-h-[44px] items-center rounded-md text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              MIT License
            </a>

            <a
              href="#privacy"
              onClick={() => setActiveHref('#privacy')}
              className="inline-flex min-h-[44px] items-center rounded-md text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              Privacy
            </a>
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <a
              href={PYPI_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="group inline-flex min-h-[44px] items-center gap-1.5 rounded-md text-xs text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              <Package className="h-4 w-4 shrink-0 text-text-muted transition-colors duration-150 group-hover:text-text-primary" strokeWidth={1.75} aria-hidden="true" />
              <span>PyPI</span>
              <ArrowUpRight
                className="h-3.5 w-3.5 shrink-0 text-text-muted transition-transform duration-150 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-text-primary"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <span className="sr-only"> (opens in new tab)</span>
            </a>

            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="group inline-flex min-h-[44px] items-center gap-1.5 rounded-md text-xs text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              <Github className="h-4 w-4 shrink-0 text-text-muted transition-colors duration-150 group-hover:text-text-primary" strokeWidth={1.75} aria-hidden="true" />
              <span>GitHub</span>
              <ArrowUpRight
                className="h-3.5 w-3.5 shrink-0 text-text-muted transition-transform duration-150 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-text-primary"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <span className="sr-only"> (opens in new tab)</span>
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
